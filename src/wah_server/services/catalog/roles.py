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


def require_action(db: Session, role: str | None, action: Action) -> None:
    """403 unless the role may do this."""
    if role == ADMIN:
        return
    rule = current_schema(db).roles.get(role or "")
    if rule is None or action not in rule.can:
        raise AppError(403, "forbidden", "Not allowed.", {"required": action})


def may_create(db: Session, actor: Actor, rule: TypeRule) -> bool:
    """Whether the person may add assets of this type."""
    return rule.create is None or _role_of(db, actor) in {ADMIN, rule.create}


def require_create(
    db: Session, actor: Actor, rule: TypeRule, action: str = "add or remove"
) -> None:
    """403 unless the person may add assets of this type."""
    if not may_create(db, actor, rule):
        raise AppError(403, "forbidden", f"Only {rule.create} can {action} a {rule.label}.")


def _role_of(db: Session, actor: Actor) -> str | None:
    if actor.user_id is not None:
        return db.get_one(User, actor.user_id).role
    return None if actor.api_key_id is not None else ADMIN  # a command on the server itself
