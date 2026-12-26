"""Syncing one keyed section of a config file into the database (dev-docs/03 Import).

Rows missing from the database are created, differing editable fields are updated,
archived rows named in the file are restored, and rows missing from the file are only
archived when asked to. Nothing is ever deleted.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.services import audit

# Some columns are compared through a read-only property (a relation's key).
READ_AS = {
    "storage_root": "storage_root_key",
    "asset_type": "asset_type_key",
}


@dataclass
class Section:
    entity: str  # audit/report name, e.g. "asset_type"
    rows: dict[str, Any]  # existing rows by key, archived ones included
    editable: list[str]
    create: Callable[[Any], Any]
    update: Callable[[Any, dict[str, Any]], Any]
    archive: Callable[[Any], Any]
    restore: Callable[[Any], Any] | None = None  # for items that aren't rows of their own
    protected: Callable[[Any], bool] = lambda _row: False  # built in: never edited/archived
    archivable: Callable[[Any], bool] = lambda _row: True
    prefix: str = ""  # report keys, e.g. "program." for one field's options
    changes: list[str] = field(default_factory=list)

    def note(self, verb: str, key: str, detail: str = "") -> None:
        self.changes.append(f"{verb} {self.entity} {self.prefix}{key}{detail}")


def sync(
    db: Session, actor: Actor, section: Section, items: Sequence[tuple[str, BaseModel]]
) -> dict[str, Any]:
    """Apply (key, item) pairs; returns the rows now matching the file, by key."""
    synced: dict[str, Any] = {}
    for key, item in items:
        synced[key] = _sync_one(db, actor, section, key, item)
    return synced


def archive_missing(section: Section, keep: set[str]) -> None:
    """Archive active rows the file doesn't name (built-in ones are kept)."""
    for key, row in sorted(section.rows.items()):
        if key in keep or row.archived_at is not None or section.protected(row):
            continue
        if not section.archivable(row):
            continue
        section.archive(row)
        section.note("archive", key)


def differences(row: Any, desired: dict[str, Any], names: list[str]) -> dict[str, Any]:
    """The editable fields whose file value differs from the row's."""
    return {name: desired[name] for name in names if _stored(row, name) != desired[name]}


def describe(row: Any, diff: dict[str, Any]) -> str:
    """`: folder 'A' → 'B'`, appended to `update path_template ocf`."""
    parts = [f"{n} {_stored(row, n)!r} → {v!r}" for n, v in diff.items()]
    return f": {'; '.join(parts)}"


def _stored(row: Any, name: str) -> Any:
    """The row's value as plain data, like the file's."""
    plain = f"{name}_json"
    return getattr(row, plain if hasattr(row, plain) else READ_AS.get(name, name))


def restore(db: Session, actor: Actor, section: Section, key: str, row: Any) -> None:
    """Un-archive a row the file names again."""
    if row.archived_at is None:
        return
    if section.restore is not None:
        section.restore(row)
    else:
        row.archived_at = None
        db.flush()
        change = audit.Change(after={"archived_at": None})
        audit.record(db, actor, f"{section.entity}.restore", row, change)
    section.note("restore", key)


def _sync_one(db: Session, actor: Actor, section: Section, key: str, item: BaseModel) -> Any:
    row = section.rows.get(key)
    if row is None:
        section.note("create", key)
        return section.create(item)
    if section.protected(row):
        return row
    restore(db, actor, section, key, row)
    diff = differences(row, item.model_dump(), section.editable)
    if diff:
        section.note("update", key, describe(row, diff))
        section.update(row, diff)
    return row
