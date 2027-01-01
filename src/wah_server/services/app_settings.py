"""Studio-wide settings stored as rows, not code (dev-docs/02 config).

Each key is defined here; a key with no row is simply not set. Callers validate a value
before saving it (e.g. project_code.set_code_template).
"""

from typing import Any

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import AppSetting
from wah_server.services import audit, config_store
from wah_server.services.common import ensure_version

PROJECT_CODE_TEMPLATE = "project_code_template"
PROJECT_FOLDER = "project_folder"  # key of the path template naming new project folders
AUTOMATIC_TAGS = "automatic_tags"  # rows of match → tag (services/automatic_tags.py)
RESOLVE_PROJECT = "resolve_project"  # what a project's first Resolve project looks like
CATALOG_PATHS = "catalog_paths"  # paths people made, by type and name (services/catalog/presets.py)
KEYS = frozenset(
    {PROJECT_CODE_TEMPLATE, PROJECT_FOLDER, AUTOMATIC_TAGS, RESOLVE_PROJECT, CATALOG_PATHS}
)


def get_row(db: Session, key: str) -> AppSetting | None:
    """The stored row for a key, or None if it was never set."""
    if key not in KEYS:
        raise AppError(404, "not_found", f"No setting '{key}'.")
    return config_store.find(db, AppSetting, key)


def get_setting(db: Session, key: str) -> Any:
    """A setting's value, or None when it isn't set."""
    row = get_row(db, key)
    return None if row is None else row.value


def set_setting(
    db: Session, actor: Actor, key: str, value: Any, expected_version: int | None
) -> AppSetting:
    """Store a setting's value (None clears it), with an audit row."""
    row = get_row(db, key)
    if row is None:
        before = {"key": key, "value": None}
        row = config_store.add(db, AppSetting, key, {"value": value})
    else:
        ensure_version(row, expected_version)
        before = audit.snapshot(row, ["key", "value"])
        config_store.change(db, row, {"value": value})
    change = audit.diff(before, audit.snapshot(row, ["key", "value"]))
    audit.record(db, actor, "app_setting.update", row, change)
    return row
