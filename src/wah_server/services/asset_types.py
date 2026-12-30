"""The global list of asset types (dev-docs/02 asset_types)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import AssetType
from wah_server.schemas.assets import AssetTypeCreate, AssetTypeUpdate
from wah_server.services import audit
from wah_server.services.app_settings import AUTOMATIC_TAGS, get_setting
from wah_server.services.common import ensure_version, get_by_uuid

AUDITED_FIELDS = ["key", "label", "description", "is_system", "archived_at"]


def list_asset_types(db: Session, *, include_archived: bool = False) -> list[AssetType]:
    """Every asset type, by key; archived ones only when asked for."""
    stmt = select(AssetType).order_by(AssetType.key)
    if not include_archived:
        stmt = stmt.where(AssetType.archived_at.is_(None))
    return list(db.scalars(stmt))


def get_active_type(db: Session, key: str) -> AssetType:
    """An asset type by key that may be given to new files (404 / 409 archived)."""
    asset_type = db.scalar(select(AssetType).where(AssetType.key == key))
    if asset_type is None:
        raise AppError(404, "unknown_asset_type", f"No asset type '{key}'.", {"key": key})
    if asset_type.archived_at is not None:
        raise AppError(409, "asset_type_archived", f"The asset type '{key}' is archived.")
    return asset_type


def create_asset_type(db: Session, actor: Actor, data: AssetTypeCreate) -> AssetType:
    """Add an asset type; its key is permanent."""
    if db.scalar(select(AssetType.id).where(AssetType.key == data.key)) is not None:
        raise AppError(409, "asset_type_key_taken", f"An asset type '{data.key}' exists.")
    asset_type = AssetType(**data.model_dump())
    db.add(asset_type)
    db.flush()
    after = audit.snapshot(asset_type, AUDITED_FIELDS)
    audit.record(db, actor, "asset_type.create", asset_type, audit.Change(after=after))
    return asset_type


def update_asset_type(
    db: Session, actor: Actor, uuid: str, data: AssetTypeUpdate, expected_version: int | None
) -> AssetType:
    """Edit an asset type's label or description (not a system type)."""
    asset_type = get_by_uuid(db, AssetType, uuid)
    ensure_version(asset_type, expected_version)
    _ensure_editable(asset_type)
    before = audit.snapshot(asset_type, AUDITED_FIELDS)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(asset_type, field, value)
    db.flush()
    change = audit.diff(before, audit.snapshot(asset_type, AUDITED_FIELDS))
    audit.record(db, actor, "asset_type.update", asset_type, change)
    return asset_type


def archive_asset_type(
    db: Session, actor: Actor, uuid: str, expected_version: int | None
) -> AssetType:
    """Stop an asset type being given to new files; files that have it keep it."""
    asset_type = get_by_uuid(db, AssetType, uuid)
    if asset_type.archived_at is not None:
        return asset_type
    ensure_version(asset_type, expected_version)
    _ensure_editable(asset_type)
    _ensure_not_automatic(db, asset_type)
    before = audit.snapshot(asset_type, AUDITED_FIELDS)
    asset_type.archived_at = utcnow()
    db.flush()
    change = audit.diff(before, audit.snapshot(asset_type, AUDITED_FIELDS))
    audit.record(db, actor, "asset_type.archive", asset_type, change)
    return asset_type


def _ensure_not_automatic(db: Session, asset_type: AssetType) -> None:
    rows = get_setting(db, AUTOMATIC_TAGS) or []
    if any(row["asset_type"] == asset_type.key for row in rows):
        raise AppError(
            409,
            "asset_type_in_use",
            f"The automatic asset types still give '{asset_type.key}'. Change that list first.",
        )


def _ensure_editable(asset_type: AssetType) -> None:
    if asset_type.is_system:
        raise AppError(
            409,
            "system_asset_type",
            f"'{asset_type.key}' is a built-in asset type and can't be changed.",
        )
