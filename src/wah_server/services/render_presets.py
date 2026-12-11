"""Render presets: a Resolve preset, what its output is and where it goes (dev-docs/10)."""

import hashlib
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.orm import Session, undefer

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import PathProfile, RenderPreset
from wah_server.schemas.resolve_config import PresetCreate, PresetUpdate
from wah_server.services import audit
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import ensure_version, get_by_uuid

AUDITED_FIELDS = [
    "key",
    "label",
    "resolve_preset_name",
    "asset_type_key",
    "path_profile",
    "link_as_proxy",
    "preset_file_sha256",
    "archived_at",
]
MAX_PRESET_FILE_BYTES = 512_000


def list_presets(db: Session, *, include_archived: bool = False) -> list[RenderPreset]:
    """Every render preset by key; archived ones only when asked for."""
    stmt = select(RenderPreset).order_by(RenderPreset.key)
    if not include_archived:
        stmt = stmt.where(RenderPreset.archived_at.is_(None))
    return list(db.scalars(stmt))


def get_active_preset(db: Session, key: str) -> RenderPreset:
    """A preset recipes may use (404 unknown, 409 archived)."""
    preset = db.scalar(select(RenderPreset).where(RenderPreset.key == key))
    if preset is None:
        raise AppError(404, "unknown_render_preset", f"No render preset '{key}'.", {"key": key})
    if preset.archived_at is not None:
        raise AppError(409, "render_preset_archived", f"Render preset '{key}' is archived.")
    return preset


def create_preset(db: Session, actor: Actor, data: PresetCreate) -> RenderPreset:
    """Add a render preset; its key is permanent."""
    if db.scalar(select(RenderPreset.id).where(RenderPreset.key == data.key)) is not None:
        raise AppError(409, "render_preset_key_taken", f"Render preset '{data.key}' exists.")
    _ensure_global_profile(db, data.path_profile)
    preset = RenderPreset(
        **data.model_dump(exclude={"asset_type"}),
        asset_type=get_active_type(db, data.asset_type),
    )
    db.add(preset)
    db.flush()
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
        preset.asset_type = get_active_type(db, changes.pop("asset_type"))
    if "path_profile" in changes:
        _ensure_global_profile(db, changes["path_profile"])
    for field, value in changes.items():
        setattr(preset, field, value)
    db.flush()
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
    preset.preset_file = content
    preset.preset_file_name = filename
    preset.preset_file_sha256 = hashlib.sha256(content).hexdigest()
    db.flush()
    after = {"preset_file_name": filename, "preset_file_sha256": preset.preset_file_sha256}
    audit.record(db, actor, "render_preset.file", preset, audit.Change(before, after))
    return preset


def preset_file(db: Session, uuid: str) -> tuple[str, bytes]:
    """The stored preset file's name and bytes (404 when none was uploaded)."""
    stmt = select(RenderPreset).where(RenderPreset.uuid == uuid).options(undefer("*"))
    preset = db.scalar(stmt)
    if preset is None or preset.preset_file is None:
        raise AppError(404, "not_found", "This render preset has no preset file.")
    return preset.preset_file_name or f"{preset.key}.xml", preset.preset_file


def _ensure_global_profile(db: Session, key: str) -> None:
    """The output profile must exist studio-wide; projects may override it."""
    exists = db.scalar(
        select(PathProfile.id).where(
            PathProfile.key == key,
            PathProfile.project_id.is_(None),
            PathProfile.archived_at.is_(None),
        )
    )
    if exists is None:
        raise AppError(404, "unknown_profile", f"No path profile '{key}'.", {"key": key})
