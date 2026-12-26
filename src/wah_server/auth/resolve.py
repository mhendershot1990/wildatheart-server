"""Turn a bearer token into a Principal (session token or API key)."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor, Principal
from wah_server.auth.tokens import api_key_prefix, hashes_match, sha256_hex
from wah_server.config import get_settings
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import AccessToken, TokenKind, User, Workstation
from wah_server.services.workstations import workstation_id_for

SLIDE_AFTER = timedelta(minutes=5)  # extend a session at most this often
KEY_TOUCH_AFTER = timedelta(minutes=1)


@dataclass(frozen=True)
class RequestInfo:
    workstation_uuid: str | None
    request_id: str | None
    ip: str | None


@dataclass(frozen=True)
class Touch:
    """Small bookkeeping writes to do after authenticating (in their own write transaction)."""

    session_id: int | None = None
    session_expires_at: datetime | None = None
    api_key_id: int | None = None
    workstation_id: int | None = None


def unauthenticated(message: str = "Missing or invalid credentials.") -> AppError:
    return AppError(401, "unauthenticated", message)


def resolve(db: Session, token: str, info: RequestInfo) -> tuple[Principal, Touch]:
    workstation_id = workstation_id_for(db, info.workstation_uuid)
    prefix = api_key_prefix(token)
    if prefix is not None:
        return _resolve_api_key(db, token, prefix, info, workstation_id)
    return _resolve_session(db, token, info, workstation_id)


def _resolve_session(
    db: Session, token: str, info: RequestInfo, workstation_id: int | None
) -> tuple[Principal, Touch]:
    now = utcnow()
    session = db.scalar(
        select(AccessToken).where(
            AccessToken.kind == TokenKind.SESSION, AccessToken.token_hash == sha256_hex(token)
        )
    )
    expires_at = session.expires_at if session is not None else None
    if session is None or expires_at is None or session.revoked_at is not None or expires_at <= now:
        raise unauthenticated("Session expired or revoked. Log in again.")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise unauthenticated()
    settings = get_settings()
    hard_limit = session.created_at + timedelta(days=settings.session_max_days)
    new_expiry = min(now + timedelta(hours=settings.session_ttl_hours), hard_limit)
    extend = new_expiry - expires_at > SLIDE_AFTER
    actor = Actor(
        label=f"user:{user.username}",
        user_id=user.id,
        workstation_id=workstation_id,
        request_id=info.request_id,
        ip=info.ip,
    )
    principal = Principal(
        actor=actor,
        user_uuid=user.uuid,
        role=user.role,
        session_id=session.id,
        must_change_password=user.must_change_password,
    )
    touch = Touch(
        session.id if extend else None, new_expiry if extend else None, None, workstation_id
    )
    return principal, touch


def _resolve_api_key(
    db: Session, token: str, prefix: str, info: RequestInfo, workstation_id: int | None
) -> tuple[Principal, Touch]:
    key = db.scalar(
        select(AccessToken).where(
            AccessToken.kind != TokenKind.SESSION, AccessToken.key_prefix == prefix
        )
    )
    now = utcnow()
    if key is None or not hashes_match(token, key.token_hash) or key.revoked_at is not None:
        raise unauthenticated()
    if key.expires_at is not None and key.expires_at <= now:
        raise unauthenticated("API key expired.")
    if key.workstation_id is not None and key.workstation_id != workstation_id:
        raise unauthenticated("This key is bound to a different workstation.")
    actor = Actor(
        label=f"key:{key.key_prefix}",
        api_key_id=key.id,
        workstation_id=workstation_id,
        request_id=info.request_id,
        ip=info.ip,
    )
    stale = key.last_used_at is None or now - key.last_used_at > KEY_TOUCH_AFTER
    principal = Principal(actor=actor, scopes=frozenset(key.scopes))
    return principal, Touch(api_key_id=key.id if stale else None, workstation_id=workstation_id)


def apply_touch(db: Session, touch: Touch) -> None:
    now = utcnow()
    if touch.session_id is not None:
        db.execute(
            update(AccessToken)
            .where(AccessToken.id == touch.session_id)
            .values(expires_at=touch.session_expires_at)
        )
    if touch.api_key_id is not None:
        db.execute(
            update(AccessToken).where(AccessToken.id == touch.api_key_id).values(last_used_at=now)
        )
    if touch.workstation_id is not None:
        db.execute(
            update(Workstation)
            .where(Workstation.id == touch.workstation_id)
            .values(last_seen_at=now)
        )


def needs_touch(touch: Touch) -> bool:
    """Workstation last-seen rides along with session/key updates, so it's at most per minute."""
    return touch.session_id is not None or touch.api_key_id is not None
