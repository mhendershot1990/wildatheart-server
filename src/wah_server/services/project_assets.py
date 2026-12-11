"""Files tools create — edits, finals, renders, proxies (dev-docs/03 Registering tool outputs)."""

from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor, Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import AssetStatus, Project, ProjectAsset, Role
from wah_server.schemas.assets import AssetCreate, AssetUpdate
from wah_server.services import audit
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import PageRequest, ensure_version, get_by_uuid, paginate
from wah_server.services.project_guard import ensure_active

AUDITED_FIELDS = ["relative_path", "status", "size_bytes", "checksum_algo", "checksum"]
RESERVATION_LIFETIME = timedelta(hours=24)
ALLOWED_STATUS_CHANGES = {
    AssetStatus.RESERVED: {AssetStatus.WRITTEN, AssetStatus.FAILED},
    AssetStatus.WRITTEN: {AssetStatus.DELETED},
}
MAY_EDIT_OTHERS = frozenset({Role.PRODUCER, Role.ADMIN})


def list_assets(
    db: Session, project_uuid: str, asset_type: str | None, page: PageRequest
) -> tuple[list[ProjectAsset], str | None]:
    """A project's tool outputs, newest first, optionally of one asset type."""
    project = get_by_uuid(db, Project, project_uuid)
    stmt = select(ProjectAsset).where(ProjectAsset.project_id == project.id)
    if asset_type is not None:
        stmt = stmt.where(ProjectAsset.asset_type.has(key=asset_type))
    return paginate(db, stmt, ProjectAsset, page)


def register_asset(db: Session, actor: Actor, project_uuid: str, data: AssetCreate) -> ProjectAsset:
    """Record a file a tool already wrote (no reservation needed)."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    _ensure_path_free(db, project, data.relative_path)
    folder, _, _ = data.relative_path.rpartition("/")
    asset = ProjectAsset(
        **data.model_dump(exclude={"asset_type"}),
        project=project,
        asset_type=get_active_type(db, data.asset_type),
        folder=folder,
        storage_root=project.storage_root,
        root_relative_path=f"{project.root_path}/{data.relative_path}",
        status=AssetStatus.WRITTEN,
        written_at=utcnow(),
        created_by_user_id=actor.user_id,
        created_by_api_key_id=actor.api_key_id,
        workstation_id=actor.workstation_id,
    )
    db.add(asset)
    db.flush()
    after = audit.snapshot(asset, AUDITED_FIELDS)
    audit.record(db, actor, "asset.register", asset, audit.Change(after=after))
    return asset


def update_asset(
    db: Session, principal: Principal, uuid: str, data: AssetUpdate, expected_version: int | None
) -> ProjectAsset:
    """Mark a reservation written (size, checksum) or failed, or a written file deleted."""
    asset = get_by_uuid(db, ProjectAsset, uuid)
    ensure_version(asset, expected_version)
    _ensure_may_edit(principal, asset)
    if data.status not in ALLOWED_STATUS_CHANGES.get(asset.status, set()):
        raise AppError(
            409,
            "illegal_transition",
            f"An asset can't go from {asset.status.value} to {data.status.value}.",
        )
    before = audit.snapshot(asset, AUDITED_FIELDS)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(asset, field, value)
    if data.status is AssetStatus.WRITTEN:
        asset.written_at = utcnow()
    db.flush()
    change = audit.diff(before, audit.snapshot(asset, AUDITED_FIELDS))
    audit.record(db, principal.actor, f"asset.{data.status.value}", asset, change)
    return asset


def expire_reservations(db: Session) -> int:
    """Reservations never written within 24 h become `failed` (run by the hourly sweeper)."""
    cutoff = utcnow() - RESERVATION_LIFETIME
    result = db.execute(
        update(ProjectAsset)
        .where(ProjectAsset.status == AssetStatus.RESERVED, ProjectAsset.reserved_at < cutoff)
        .values(status=AssetStatus.FAILED, version=ProjectAsset.version + 1)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount  # type: ignore[attr-defined]


def _ensure_may_edit(principal: Principal, asset: ProjectAsset) -> None:
    actor = principal.actor
    own = (actor.user_id is not None and actor.user_id == asset.created_by_user_id) or (
        actor.api_key_id is not None and actor.api_key_id == asset.created_by_api_key_id
    )
    if not own and principal.role not in MAY_EDIT_OTHERS:
        raise AppError(403, "forbidden", "Only whoever created this asset, or a producer.")


def _ensure_path_free(db: Session, project: Project, relative_path: str) -> None:
    existing = db.scalar(
        select(ProjectAsset.id).where(
            ProjectAsset.project_id == project.id, ProjectAsset.relative_path == relative_path
        )
    )
    if existing is not None:
        raise AppError(
            409, "asset_path_taken", f"{relative_path} is already registered in this project."
        )
