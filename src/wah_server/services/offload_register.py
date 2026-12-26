"""Registering an offload: start it, then receive the card manifest in pages (dev-docs/03 §2)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor, Principal
from wah_server.errors import AppError
from wah_server.models import (
    AssetFile,
    ManifestLine,
    Offload,
    OffloadDestination,
    OffloadStatus,
    Project,
    UploadPage,
    Workstation,
)
from wah_server.schemas.offloads import DestinationRequest, ManifestPage, OffloadStart
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.offload_reopen import MANIFEST, reopen
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_overrides import ensure_usable
from wah_server.services.project_guard import ensure_active
from wah_server.services.roll_names import derived_roll_name
from wah_server.services.shoot_columns import camera_columns, day_columns, put_on_card
from wah_server.services.workstation_mounts import require_mount


def start_offload(db: Session, principal: Principal, data: OffloadStart) -> Offload:
    """Register the card (or reopen it for a new attempt), with its destinations."""
    project = get_by_uuid(db, Project, data.project)
    ensure_active(project)
    station = _workstation(db, principal.actor)
    name = data.roll_name or derived_roll_name(
        db, project, data.volume_name, data.volume_uuid, data.source_root
    )
    ensure_usable(db, project, data.layout, data.profile_overrides)
    offload = _card(db, project, name, data)
    offload.workstation_id = station.id
    offload.started_by_user_id = principal.actor.user_id
    _apply_request(offload, data)
    db.flush()
    _assign(db, offload, data)
    _add_destinations(db, offload, station, data.destinations)
    after = {
        "roll": offload.name,
        "attempt": offload.attempt,
        "layout": data.layout.value,
        "files": data.file_count,
        "bytes": data.bytes,
        "overrides": len(data.profile_overrides),
    }
    audit.record(db, principal.actor, "offload.start", offload, audit.Change(after=after))
    return offload


def _apply_request(offload: Offload, data: OffloadStart) -> None:
    offload.source_root = data.source_root
    offload.is_reoffload = data.reoffload
    offload.expected_file_count = data.file_count
    offload.expected_bytes = data.bytes
    offload.layout = data.layout
    offload.as_is_folder = data.as_is_folder
    offload.excluded_paths = data.exclude
    offload.profile_overrides = data.profile_overrides


def _assign(db: Session, offload: Offload, data: OffloadStart) -> None:
    """The camera and day sent with the card. Once it has files, only PATCH changes them."""
    registered = select(AssetFile.id).where(AssetFile.offload_id == offload.id).limit(1)
    if db.scalar(registered) is not None:
        return
    camera = CAMERAS.in_project(db, offload.project, data.camera_uuid)
    day = DAYS.in_project(db, offload.project, data.shoot_day_uuid)
    put_on_card(db, offload, camera_columns(camera) | day_columns(day))


def _add_destinations(
    db: Session, offload: Offload, station: Workstation, requests: list[DestinationRequest]
) -> None:
    nas_mount = ""
    if any(r.kind == "nas" for r in requests):
        nas_mount = require_mount(db, station.id, offload.project.storage_root)
    for request in requests:
        db.add(_destination(offload, nas_mount, request))
    db.flush()


def add_manifest_page(db: Session, uuid: str, page: ManifestPage) -> int:
    """Stage one page of manifest lines; a page sent twice is ignored. Returns lines staged."""
    offload = get_registering(db, uuid)
    if not record_page(db, offload, MANIFEST, page.page, len(page.lines)):
        return staged_count(db, offload)
    _ensure_new_paths(db, offload, [entry.path for entry in page.lines])
    for entry in page.lines:
        line = ManifestLine(
            offload_id=offload.id, path=entry.path, size_bytes=entry.size, mtime=entry.mtime
        )
        db.add(line)
    db.flush()
    return staged_count(db, offload)


def _ensure_new_paths(db: Session, offload: Offload, paths: list[str]) -> None:
    repeated = len(set(paths)) != len(paths)
    if not repeated:
        clash = select(ManifestLine.path).where(
            ManifestLine.offload_id == offload.id, ManifestLine.path.in_(paths)
        )
        repeated = db.scalar(clash.limit(1)) is not None
    if repeated:
        raise AppError(422, "duplicate_manifest_path", "A file appears twice in the manifest.")


def get_registering(db: Session, uuid: str) -> Offload:
    """The offload, which must still be accepting manifest pages."""
    offload = get_by_uuid(db, Offload, uuid)
    if offload.status is not OffloadStatus.REGISTERING:
        raise AppError(409, "offload_already_committed", "This offload's manifest is complete.")
    return offload


def staged_count(db: Session, offload: Offload) -> int:
    return db.scalar(select(func.count()).where(ManifestLine.offload_id == offload.id)) or 0


def record_page(db: Session, offload: Offload, stream: str, page: int, lines: int) -> bool:
    """Remember that a page arrived; False if it already had (an idempotent resend)."""
    seen = db.scalar(
        select(UploadPage.id).where(
            UploadPage.offload_id == offload.id,
            UploadPage.stream == stream,
            UploadPage.page == page,
        )
    )
    if seen is not None:
        return False
    db.add(UploadPage(offload_id=offload.id, stream=stream, page=page, line_count=lines))
    return True


def _workstation(db: Session, actor: Actor) -> Workstation:
    if actor.workstation_id is None:
        raise AppError(422, "workstation_required", "Send X-WAH-Workstation with offloads.")
    return db.get_one(Workstation, actor.workstation_id)


def _card(db: Session, project: Project, name: str, data: OffloadStart) -> Offload:
    """The card's one row in the project: new, or reopened for the next attempt."""
    if data.volume_uuid:
        _ensure_card_not_elsewhere(db, project, data.volume_uuid, name)
    offload = db.scalar(
        select(Offload).where(Offload.project_id == project.id, Offload.name == name)
    )
    if offload is not None:
        reopen(db, offload, confirmed=data.reoffload)
        return offload
    offload = Offload(
        project=project,
        name=name,
        volume_name=data.volume_name,
        volume_uuid=data.volume_uuid,
        source_root=data.source_root,
        attempt=1,
        past_copy_job_ids=[],
    )
    db.add(offload)
    return offload


def _ensure_card_not_elsewhere(db: Session, project: Project, volume_uuid: str, name: str) -> None:
    other = db.scalar(
        select(Offload).where(
            Offload.project_id == project.id,
            Offload.volume_uuid == volume_uuid,
            Offload.name != name,
        )
    )
    if other is not None:
        raise AppError(
            409,
            "card_already_registered_as",
            f"This card was already registered as roll {other.name}.",
            {"roll": other.uuid, "roll_name": other.name},
        )


def _destination(
    offload: Offload, nas_mount: str, request: DestinationRequest
) -> OffloadDestination:
    """NAS: the project folder on its storage root. Shuttle: `<volume>/<project code>`."""
    project = offload.project
    storage_root_id = None
    if request.kind == "nas":
        storage_root_id = project.storage_root_id
        relative = project.root_path
        absolute = f"{nas_mount.rstrip('/')}/{project.root_path}"
    else:
        volume = (request.volume_path or "").rstrip("/")
        relative = f"shuttle:{volume.rsplit('/', 1)[-1]}/{project.code}"
        absolute = f"{volume}/{project.code}"
    return OffloadDestination(
        offload=offload,
        offload_attempt=offload.attempt,
        storage_root_id=storage_root_id,
        label=request.label,
        destination_path=relative,
        absolute_destination_path=absolute,
    )
