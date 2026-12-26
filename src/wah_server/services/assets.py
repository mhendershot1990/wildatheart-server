"""Listing assets, and registering the files tools create: edits, finals, renders, proxies
(dev-docs/03 Registering tool outputs)."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor, Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import Asset, AssetFile, AssetStatus, Project, Role
from wah_server.schemas.assets import AssetCreate, AssetUpdate
from wah_server.services import audit
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import PageRequest, ensure_version, get_by_uuid, paginate
from wah_server.services.output_files import NewOutput, add_output, output_file
from wah_server.services.project_guard import ensure_active

FILE_FIELDS = {"size_bytes", "checksum_algo", "checksum"}
RESERVATION_LIFETIME = timedelta(hours=24)
ALLOWED_STATUS_CHANGES = {
    AssetStatus.RESERVED: {AssetStatus.WRITTEN, AssetStatus.FAILED},
    AssetStatus.WRITTEN: {AssetStatus.DELETED},
}
MAY_EDIT_OTHERS = frozenset({Role.PRODUCER, Role.ADMIN})


@dataclass(frozen=True)
class AssetFilters:
    """Query parameters of GET /assets."""

    project: str | None = None
    asset_type: str | None = None
    status: AssetStatus | None = None
    camera: str | None = None  # its label
    project_day: int | None = None
    source: str | None = None  # uuid of the asset it was made from
    offload: str | None = None


def list_assets(
    db: Session, filters: AssetFilters, page: PageRequest
) -> tuple[list[Asset], str | None]:
    """Clips, cards' loose files and tool outputs, newest first."""
    stmt = select(Asset)
    if filters.project is not None:
        project = get_by_uuid(db, Project, filters.project)
        stmt = stmt.where(Asset.project_id == project.id)
    if filters.asset_type is not None:
        stmt = stmt.where(Asset.asset_type.has(key=filters.asset_type))
    if filters.source is not None:
        stmt = stmt.where(Asset.source.has(uuid=filters.source))
    if filters.offload is not None:
        stmt = stmt.where(Asset.offload.has(uuid=filters.offload))
    exact = {
        Asset.status: filters.status,
        Asset.camera_label: filters.camera,
        Asset.project_day: filters.project_day,
    }
    stmt = stmt.where(*(column == value for column, value in exact.items() if value is not None))
    return paginate(db, stmt, Asset, page)


def register_asset(db: Session, actor: Actor, project_uuid: str, data: AssetCreate) -> Asset:
    """Record a file a tool already wrote (no reservation needed)."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    new = NewOutput(
        project=project,
        asset_type=get_active_type(db, data.asset_type),
        storage_root=project.storage_root,
        relative_path=data.relative_path,
        root_relative_path=f"{project.root_path}/{data.relative_path}",
        folder=data.relative_path.rpartition("/")[0],
        tool=data.tool,
    )
    asset = add_output(db, actor, new, AssetStatus.WRITTEN)
    _set_file(output_file(asset), data)
    db.flush()
    audit.record(db, actor, "asset.register", asset, audit.Change(after=_snapshot(asset)))
    return asset


def update_asset(
    db: Session, principal: Principal, uuid: str, data: AssetUpdate, expected_version: int | None
) -> Asset:
    """Mark a reservation written (size, checksum) or failed, or a written file deleted."""
    asset = get_by_uuid(db, Asset, uuid)
    ensure_version(asset, expected_version)
    _ensure_may_edit(principal, asset)
    if data.status not in ALLOWED_STATUS_CHANGES.get(asset.status, set()):
        raise AppError(
            409,
            "illegal_transition",
            f"An asset can't go from {asset.status.value} to {data.status.value}.",
        )
    before = _snapshot(asset)
    asset.status = data.status
    _set_file(output_file(asset), data)
    if data.status is AssetStatus.WRITTEN:
        asset.written_at = utcnow()
    db.flush()
    change = audit.diff(before, _snapshot(asset))
    audit.record(db, principal.actor, f"asset.{data.status.value}", asset, change)
    return asset


def expire_reservations(db: Session) -> int:
    """Reservations never written within 24 h become `failed` (run by the hourly sweeper)."""
    cutoff = utcnow() - RESERVATION_LIFETIME
    result = db.execute(
        update(Asset)
        .where(Asset.status == AssetStatus.RESERVED, Asset.reserved_at < cutoff)
        .values(status=AssetStatus.FAILED, version=Asset.version + 1)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount  # type: ignore[attr-defined]


def _ensure_may_edit(principal: Principal, asset: Asset) -> None:
    actor = principal.actor
    own = (actor.user_id is not None and actor.user_id == asset.created_by_user_id) or (
        actor.api_key_id is not None and actor.api_key_id == asset.created_by_api_key_id
    )
    if not own and principal.role not in MAY_EDIT_OTHERS:
        raise AppError(403, "forbidden", "Only whoever created this asset, or a producer.")


def _set_file(file: AssetFile, data: AssetCreate | AssetUpdate) -> None:
    for name in FILE_FIELDS & data.model_fields_set:
        setattr(file, name, getattr(data, name))


def _snapshot(asset: Asset) -> dict[str, Any]:
    file = audit.snapshot(output_file(asset), ["relative_path", *sorted(FILE_FIELDS)])
    return file | audit.snapshot(asset, ["status"])
