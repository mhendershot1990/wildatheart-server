"""Audit rows, written inside the same transaction as the change they describe."""

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Any

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.base import Base
from wah_server.models import AuditLog

SECRET_FIELDS = frozenset({"password_hash", "key_hash", "token_hash"})


@dataclass(frozen=True)
class EntityRef:
    """For audited things that aren't table rows, e.g. a backup file."""

    entity_type: str
    uuid: str | None = None


@dataclass(frozen=True)
class Change:
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None


def _jsonable(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, date):  # datetime is a date too
        return value.isoformat()
    return value


def snapshot(entity: Base, fields: list[str]) -> dict[str, Any]:
    """The named fields of an entity as JSON-safe values. Secrets are never included."""
    return {f: _jsonable(getattr(entity, f)) for f in fields if f not in SECRET_FIELDS}


def diff(before: dict[str, Any], after: dict[str, Any]) -> Change:
    """Only the fields that changed."""
    changed = [key for key in after if before.get(key) != after[key]]
    return Change({k: before.get(k) for k in changed}, {k: after[k] for k in changed})


def record(
    db: Session, actor: Actor, action: str, entity: Base | EntityRef, change: Change | None = None
) -> None:
    change = change or Change()
    is_ref = isinstance(entity, EntityRef)
    entity_type = entity.entity_type if is_ref else entity.__tablename__
    db.add(
        AuditLog(
            actor_user_id=actor.user_id,
            actor_api_key_id=actor.api_key_id,
            actor_label=actor.label,
            workstation_id=actor.workstation_id,
            action=action,
            entity_type=entity_type,
            entity_uuid=getattr(entity, "uuid", None),
            before_json=change.before,
            after_json=change.after,
            request_id=actor.request_id,
            ip=actor.ip,
        )
    )
