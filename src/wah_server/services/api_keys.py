"""Creating and revoking API keys (dev-docs/05 Tools)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.permissions import KNOWN_SCOPES
from wah_server.auth.principal import Actor
from wah_server.auth.tokens import new_api_key
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import AccessToken, TokenKind, Workstation
from wah_server.schemas.admin import ApiKeyCreate
from wah_server.services import audit
from wah_server.services.common import get_by_uuid


def list_api_keys(db: Session) -> list[AccessToken]:
    """Every API key, newest first; login sessions are not keys."""
    stmt = select(AccessToken).where(AccessToken.kind != TokenKind.SESSION)
    return list(db.scalars(stmt.order_by(AccessToken.created_at.desc())))


def get_api_key(db: Session, uuid: str) -> AccessToken:
    """One API key by uuid; a login session's uuid is a 404 like any unknown one."""
    key = db.scalar(
        select(AccessToken).where(AccessToken.kind != TokenKind.SESSION, AccessToken.uuid == uuid)
    )
    if key is None:
        raise AppError(404, "not_found", "No API key with that id.")
    return key


def create_api_key(db: Session, actor: Actor, data: ApiKeyCreate) -> tuple[AccessToken, str]:
    """Create a key; returns it with the full secret, which is never stored or shown again."""
    unknown = set(data.scopes) - KNOWN_SCOPES
    if unknown:
        raise AppError(422, "unknown_scope", "Unknown scopes.", {"scopes": sorted(unknown)})
    workstation = (
        get_by_uuid(db, Workstation, data.workstation_uuid) if data.workstation_uuid else None
    )
    if actor.user_id is None:
        raise AppError(403, "forbidden", "API keys can only be created by a person.")
    secret = new_api_key()
    key = AccessToken(
        name=data.name,
        kind=data.kind,
        scopes=sorted(set(data.scopes)),
        key_prefix=secret.prefix,
        token_hash=secret.token_hash,
        workstation=workstation,
        user_id=actor.user_id,
        expires_at=data.expires_at,
    )
    db.add(key)
    db.flush()
    after = audit.snapshot(key, ["name", "kind", "key_prefix", "scopes", "workstation_uuid"])
    audit.record(db, actor, "api_key.create", key, audit.Change(after=after))
    return key, secret.full_key


def revoke_api_key(db: Session, actor: Actor, uuid: str) -> AccessToken:
    """Stop a key working, now and for good."""
    key = get_api_key(db, uuid)
    if key.revoked_at is None:
        key.revoked_at = utcnow()
        audit.record(db, actor, "api_key.revoke", key)
    return key
