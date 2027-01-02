"""Login, logout, password change and session revocation (dev-docs/05 People)."""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from wah_server.auth.passwords import (
    hash_password,
    needs_rehash,
    validate_password,
    verify_password,
)
from wah_server.auth.principal import Actor
from wah_server.auth.tokens import new_session_token, sha256_hex
from wah_server.config import get_settings
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import ADMIN_ROLE, AccessToken, TokenKind, User
from wah_server.services import audit

log = logging.getLogger(__name__)

MAX_FAILED_LOGINS = 10
LOCKOUT = timedelta(minutes=15)


@dataclass(frozen=True)
class LoginAttempt:
    username: str
    password: str
    ip: str | None
    user_agent: str | None
    workstation_id: int | None
    request_id: str | None


@dataclass(frozen=True)
class LoginResult:
    user: User | None = None
    token: str | None = None
    expires_at: datetime | None = None
    error: AppError | None = None


def actor_for(user: User, attempt: LoginAttempt) -> Actor:
    return Actor(
        label=f"user:{user.username}",
        user_id=user.id,
        workstation_id=attempt.workstation_id,
        request_id=attempt.request_id,
        ip=attempt.ip,
    )


def login(db: Session, attempt: LoginAttempt) -> LoginResult:
    """Check credentials. Failures are returned, not raised, so the failure count is committed."""
    user = db.scalar(select(User).where(User.username == attempt.username.lower()))
    now = utcnow()
    if user is not None and user.locked_until is not None and user.locked_until > now:
        return LoginResult(error=AppError(423, "locked", "Account locked. Try again later."))
    password_ok = verify_password(user.password_hash if user else None, attempt.password)
    if user is None or not password_ok or not user.is_active:
        log.warning("Failed login for %r from %s", attempt.username, attempt.ip)
        if user is not None and not password_ok:
            _register_failure(db, user, attempt, now)
        return LoginResult(
            error=AppError(401, "invalid_credentials", "Wrong username or password.")
        )
    return _start_session(db, user, attempt, now)


def _register_failure(db: Session, user: User, attempt: LoginAttempt, now: datetime) -> None:
    user.failed_logins += 1
    if user.failed_logins >= MAX_FAILED_LOGINS:
        user.failed_logins = 0
        user.locked_until = now + LOCKOUT
        audit.record(db, actor_for(user, attempt), "auth.lockout", user)


def _start_session(db: Session, user: User, attempt: LoginAttempt, now: datetime) -> LoginResult:
    user.failed_logins = 0
    user.last_login_at = now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(attempt.password)
    token = new_session_token()
    session = AccessToken(
        kind=TokenKind.SESSION,
        user_id=user.id,
        token_hash=sha256_hex(token),
        workstation_id=attempt.workstation_id,
        ip=attempt.ip,
        user_agent=(attempt.user_agent or "")[:300] or None,
        expires_at=now + timedelta(hours=get_settings().session_ttl_hours),
    )
    db.add(session)
    db.flush()
    audit.record(db, actor_for(user, attempt), "auth.login", user)
    return LoginResult(user=user, token=token, expires_at=session.expires_at)


def logout(db: Session, actor: Actor, session_id: int) -> None:
    session = db.get(AccessToken, session_id)
    if session is not None and session.revoked_at is None:
        session.revoked_at = utcnow()
        user = db.get(User, session.user_id)
        if user is not None:
            audit.record(db, actor, "auth.logout", user)


def change_password(db: Session, actor: Actor, session_id: int, change: tuple[str, str]) -> User:
    """Change the caller's own password and log out their other sessions."""
    current, new = change
    session = db.get(AccessToken, session_id)
    user = db.get(User, session.user_id) if session else None
    if user is None:
        raise AppError(401, "unauthenticated", "Session not found.")
    if not verify_password(user.password_hash, current):
        raise AppError(403, "wrong_password", "Current password is wrong.")
    validate_password(new, username=user.username, is_admin=user.role == ADMIN_ROLE)
    user.password_hash = hash_password(new)
    user.must_change_password = False
    db.flush()
    revoke_user_sessions(db, user.id, keep_session_id=session_id)
    audit.record(db, actor, "auth.change_password", user)
    return user


def revoke_user_sessions(db: Session, user_id: int, keep_session_id: int | None = None) -> None:
    """Log a user out everywhere. API keys they created keep working."""
    stmt = update(AccessToken).where(
        AccessToken.kind == TokenKind.SESSION,
        AccessToken.user_id == user_id,
        AccessToken.revoked_at.is_(None),
    )
    if keep_session_id is not None:
        stmt = stmt.where(AccessToken.id != keep_session_id)
    db.execute(stmt.values(revoked_at=utcnow()))
