"""Studio-wide settings stored as rows, not code (dev-docs/02 settings).

A key with no row is simply not set. Callers check a value before saving it.
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import Setting
from wah_server.services import audit

PATH_PRESETS = "path_presets"  # paths people made, by type and name (services/catalog/presets.py)


def get_setting(db: Session, key: str) -> Any:
    """A setting's value, or None when it isn't set."""
    return db.scalar(select(Setting.value).where(Setting.key == key))


def set_setting(db: Session, actor: Actor, key: str, value: Any) -> None:
    """Store a setting's value, with an audit row."""
    row = db.scalar(select(Setting).where(Setting.key == key))
    if row is None:
        row = Setting(key=key, value=None)
        db.add(row)
    before = audit.snapshot(row, ["key", "value"])
    row.value = value
    db.flush()
    change = audit.diff(before, audit.snapshot(row, ["key", "value"]))
    audit.record(db, actor, "setting.update", row, change)
