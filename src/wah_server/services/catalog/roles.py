"""Who may do what: the roles in schema.yml, and `admin`, which is built in."""

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import Role, User
from wah_server.services.catalog.schema_file import Action, TypeRule
from wah_server.services.catalog.schema_store import current_schema, find_schema

ADMIN = Role.ADMIN.value


def role_names(db: Session) -> list[str]:
    """The roles a person can have. Until a schema is loaded: today's."""
    schema = find_schema(db)
    return [ADMIN, *schema.roles] if schema else [role.value for role in Role]


def check_role(db: Session, role: str) -> None:
    """422 for a role that doesn't exist."""
    known = role_names(db)
    if role not in known:
        raise AppError(422, "unknown_role", f"There is no role '{role}': {', '.join(known)}.")


def _may(db: Session, role: str | None, action: Action) -> bool:
    if role == ADMIN:
        return True
    rule = current_schema(db).roles.get(role or "")
    return rule is not None and action in rule.can


def require_action(db: Session, role: str | None, action: Action) -> None:
    """403 unless the role may do this."""
    if not _may(db, role, action):
        raise AppError(403, "forbidden", "Not allowed.", {"required": action})


def require_create(db: Session, actor: Actor, rule: TypeRule) -> None:
    """403 unless the person may add assets of this type."""
    if rule.create is None or _role_of(db, actor) in {ADMIN, rule.create}:
        return
    raise AppError(403, "forbidden", f"Only {rule.create} can add or remove a {rule.label}.")


def can_write(db: Session, actor: Actor) -> bool:
    """Whether the person may add assets."""
    return _may(db, _role_of(db, actor), "write")


def is_admin(db: Session, actor: Actor) -> bool:
    """Whether this is an admin, or a command on the server itself."""
    return _role_of(db, actor) == ADMIN


def _role_of(db: Session, actor: Actor) -> str | None:
    if actor.user_id is not None:
        return db.get_one(User, actor.user_id).role
    return None if actor.api_key_id is not None else ADMIN  # a command on the server itself
