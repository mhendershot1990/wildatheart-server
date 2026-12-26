"""Render presets: a Resolve preset, what its output is and where it goes (dev-docs/10)."""

import hashlib
from base64 import b64decode, b64encode
from pathlib import PurePosixPath

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import PathTemplate, PathType, RenderPreset
from wah_server.schemas.resolve_config import PresetCreate, PresetUpdate
from wah_server.services import audit, config_store
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import ensure_version, get_by_uuid

AUDITED_FIELDS = [
    "key",
    "label",
    "resolve_preset_name",
    "asset_type_key",
    "path_template",
    "link_as_proxy",
    "preset_file_sha256",
    "archived_at",
]
MAX_PRESET_FILE_BYTES = 512_000


def list_presets(db: Session, *, include_archived: bool = False) -> list[RenderPreset]:
    """Every render preset by key; archived ones only when asked for."""
    return config_store.rows(db, RenderPreset, archived=include_archived)


def get_active_preset(db: Session, key: str) -> RenderPreset:
    """A preset recipes may use (404 unknown, 409 archived)."""
    preset = config_store.find(db, RenderPreset, key)
    if preset is None:
        raise AppError(404, "unknown_render_preset", f"No render preset '{key}'.", {"key": key})
    if preset.archived_at is not None:
        raise AppError(409, "render_preset_archived", f"Render preset '{key}' is archived.")
    return preset


def create_preset(db: Session, actor: Actor, data: PresetCreate) -> RenderPreset:
    """Add a render preset; its key is permanent."""
    if config_store.find(db, RenderPreset, data.key) is not None:
        raise AppError(409, "render_preset_key_taken", f"Render preset '{data.key}' exists.")
    _ensure_render_path(db, data.path_template)
    get_active_type(db, data.asset_type)
    preset = config_store.add(db, RenderPreset, data.key, data.model_dump(exclude={"key"}))
    after = audit.snapshot(preset, AUDITED_FIELDS)
    audit.record(db, actor, "render_preset.create", preset, audit.Change(after=after))
    return preset


def update_preset(
    db: Session, actor: Actor, uuid: str, data: PresetUpdate, expected_version: int | None
) -> RenderPreset:
    """Edit a preset. Jobs already sent keep the options they were sent with."""
    preset = get_by_uuid(db, RenderPreset, uuid)
    ensure_version(preset, expected_version)
    before = audit.snapshot(preset, AUDITED_FIELDS)
    changes = data.model_dump(exclude_unset=True)
    if "asset_type" in changes:
        get_active_type(db, changes["asset_type"])
    if "path_template" in changes:
        _ensure_render_path(db, changes["path_template"])
    config_store.change(db, preset, changes)
    change = audit.diff(before, audit.snapshot(preset, AUDITED_FIELDS))
    audit.record(db, actor, "render_preset.update", preset, change)
    return preset


def archive_preset(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> RenderPreset:
    """Stop recipes using a preset; proxies already rendered with it keep it."""
    preset = get_by_uuid(db, RenderPreset, uuid)
    if preset.archived_at is not None:
        return preset
    ensure_version(preset, expected_version)
    preset.archived_at = utcnow()
    db.flush()
    audit.record(db, actor, "render_preset.archive", preset)
    return preset


def set_preset_file(
    db: Session, actor: Actor, uuid: str, filename: str, content: bytes
) -> RenderPreset:
    """Store the exported preset (.xml) workers import when theirs is missing or differs."""
    if not content or len(content) > MAX_PRESET_FILE_BYTES:
        raise AppError(422, "invalid_preset_file", "The preset file is empty or too large.")
    preset = get_by_uuid(db, RenderPreset, uuid)
    # Browsers may send a full client path; keep only the file name.
    filename = PurePosixPath(filename.replace("\\", "/")).name[:200] or f"{preset.key}.xml"
    before = {"preset_file_sha256": preset.preset_file_sha256}
    after = {
        "preset_file_name": filename,
        "preset_file_sha256": hashlib.sha256(content).hexdigest(),
    }
    config_store.change(db, preset, {**after, "preset_file": b64encode(content).decode()})
    audit.record(db, actor, "render_preset.file", preset, audit.Change(before, after))
    return preset


def preset_file(db: Session, uuid: str) -> tuple[str, bytes]:
    """The stored preset file's name and bytes (404 when none was uploaded)."""
    preset = get_by_uuid(db, RenderPreset, uuid)
    if preset.preset_file is None:
        raise AppError(404, "not_found", "This render preset has no preset file.")
    return preset.preset_file_name or f"{preset.key}.xml", b64decode(preset.preset_file)


def _ensure_render_path(db: Session, key: str) -> None:
    """The output needs a studio path template of type render; projects may have their own."""
    path_template = config_store.find(db, PathTemplate, key)
    if path_template is None or path_template.archived_at is not None:
        raise AppError(404, "unknown_path_template", f"No path template '{key}'.", {"key": key})
    if path_template.type is not PathType.RENDER:
        raise AppError(422, "wrong_path_type", f"'{key}' must be a path template of type render.")
