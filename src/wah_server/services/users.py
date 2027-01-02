"""Creating and administering users (dev-docs/05 Roles, First admin account)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.passwords import hash_password, validate_password
from wah_server.auth.principal import Actor
from wah_server.auth.tokens import new_temporary_password
from wah_server.errors import AppError
from wah_server.models import ADMIN_ROLE, User
from wah_server.schemas.users import UserCreate, UserUpdate
from wah_server.services import audit
from wah_server.services.catalog.roles import check_role
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.sessions import revoke_user_sessions

AUDITED_FIELDS = ["username", "display_name", "email", "role", "is_active"]


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.username)))


def create_user(db: Session, actor: Actor, data: UserCreate, action: str = "user.create") -> User:
    """Create a user who must change their password at first login."""
    username = data.username.lower()
    if db.scalar(select(User.id).where(User.username == username)) is not None:
        raise AppError(409, "username_taken", "That username is already in use.")
    check_role(db, data.role)
    validate_password(data.password, username=username, is_admin=data.role == ADMIN_ROLE)
    user = User(
        username=username,
        display_name=data.display_name,
        email=data.email,
        role=data.role,
        password_hash=hash_password(data.password),
        must_change_password=True,
    )
    db.add(user)
    db.flush()
    audit.record(db, actor, action, user, audit.Change(after=audit.snapshot(user, AUDITED_FIELDS)))
    return user


def update_user(
    db: Session, actor: Actor, user_uuid: str, data: UserUpdate, expected_version: int | None
) -> User:
    """Edit name, email, role or active flag. Refuses to remove the last active admin."""
    user = get_by_uuid(db, User, user_uuid)
    ensure_version(user, expected_version)
    before = audit.snapshot(user, AUDITED_FIELDS)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    check_role(db, user.role)
    _ensure_an_admin_remains(db, user)
    db.flush()
    if not user.is_active:
        revoke_user_sessions(db, user.id)
    audit.record(
        db, actor, "user.update", user, audit.diff(before, audit.snapshot(user, AUDITED_FIELDS))
    )
    return user


def reset_password(db: Session, actor: Actor, user_uuid: str) -> tuple[User, str]:
    """Set a one-time temporary password, unlock the account and log the user out everywhere."""
    user = get_by_uuid(db, User, user_uuid)
    temporary = new_temporary_password()
    user.password_hash = hash_password(temporary)
    user.must_change_password = True
    user.failed_logins = 0
    user.locked_until = None
    db.flush()
    revoke_user_sessions(db, user.id)
    audit.record(db, actor, "user.reset_password", user)
    return user, temporary


def _ensure_an_admin_remains(db: Session, changed: User) -> None:
    db.flush()
    active_admins = db.scalar(
        select(func.count()).select_from(User).where(User.role == ADMIN_ROLE, User.is_active)
    )
    if not active_admins:
        raise AppError(409, "last_admin", f"{changed.username} is the last active admin.")
