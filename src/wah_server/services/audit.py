"""Audit rows, written inside the same transaction as the change they describe."""

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.base import Base
from wah_server.models import AuditLog, Config
from wah_server.services import event_feed
from wah_server.services.common import PageRequest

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


def snapshot(entity: Base | BaseModel, fields: list[str]) -> dict[str, Any]:
    """The named fields of an entity as JSON-safe values. Secrets are never included."""
    return {f: _jsonable(getattr(entity, f)) for f in fields if f not in SECRET_FIELDS}


def diff(before: dict[str, Any], after: dict[str, Any]) -> Change:
    """Only the fields that changed."""
    changed = [key for key in after if before.get(key) != after[key]]
    return Change({k: before.get(k) for k in changed}, {k: after[k] for k in changed})


def _entity_type(entity: Base | EntityRef) -> str:
    if isinstance(entity, EntityRef):
        return entity.entity_type
    return entity.config_kind.value if isinstance(entity, Config) else entity.__tablename__


def record(
    db: Session, actor: Actor, action: str, entity: Base | EntityRef, change: Change | None = None
) -> None:
    change = change or Change()
    db.add(
        AuditLog(
            actor_user_id=actor.user_id,
            actor_api_key_id=actor.api_key_id,
            actor_label=actor.label,
            workstation_id=actor.workstation_id,
            action=action,
            entity_type=_entity_type(entity),
            entity_uuid=getattr(entity, "uuid", None),
            before_json=change.before,
            after_json=change.after,
            request_id=actor.request_id,
            ip=actor.ip,
        )
    )
    event_feed.from_audit(db, action, entity)


def list_entries(
    db: Session, filters: dict[str, str | None], page: PageRequest
) -> tuple[list[AuditLog], str | None]:
    """Audit rows newest first, filtered by exact column values; the cursor is the last row id."""
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(page.limit + 1)
    for column in ("entity_type", "entity_uuid", "action"):
        value = filters.get(column)
        if value is not None:
            stmt = stmt.where(getattr(AuditLog, column) == value)
    if page.cursor is not None and page.cursor.isdigit():
        stmt = stmt.where(AuditLog.id < int(page.cursor))
    rows = list(db.scalars(stmt))
    next_cursor = str(rows[page.limit - 1].id) if len(rows) > page.limit else None
    return rows[: page.limit], next_cursor


def filter_choices(db: Session) -> dict[str, list[str]]:
    """The entity types and actions that occur in the log, for filter dropdowns."""
    return {
        column: list(db.scalars(select(getattr(AuditLog, column)).distinct().order_by(column)))
        for column in ("entity_type", "action")
    }
