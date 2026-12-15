"""Registering an offload: start it, then receive the card manifest in pages (dev-docs/03 §2)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor, Principal
from wah_server.errors import AppError
from wah_server.models import (
    CardFormat,
    ManifestLine,
    Offload,
    OffloadDestination,
    OffloadStatus,
    Project,
    Roll,
    UploadPage,
    Workstation,
)
from wah_server.schemas.offloads import DestinationRequest, ManifestPage, OffloadStart
from wah_server.schemas.rolls import RollCreate
from wah_server.services import audit, rolls
from wah_server.services.common import get_by_uuid
from wah_server.services.plan_overrides import ensure_usable
from wah_server.services.project_guard import ensure_active
from wah_server.services.roll_names import derived_roll_name
from wah_server.services.workstation_mounts import require_mount

MANIFEST = "manifest"


def start_offload(db: Session, principal: Principal, data: OffloadStart) -> Offload:
    """Create the offload (status `registering`) and its destination roots for this workstation."""
    project = get_by_uuid(db, Project, data.project)
    ensure_active(project)
    station = _workstation(db, principal.actor)
    name = data.roll_name or derived_roll_name(
        db, project, data.volume_name, data.volume_uuid, data.source_root
    )
    ensure_usable(db, project, data.layout, data.profile_overrides)
    roll = _roll_for(db, principal.actor, project, name, data)
    offload = Offload(
        project=project,
        roll=roll,
        workstation_id=station.id,
        started_by_user_id=principal.actor.user_id,
        source_root=data.source_root,
        is_reoffload=data.reoffload,
        expected_file_count=data.file_count,
        expected_bytes=data.bytes,
        layout=data.layout,
        as_is_folder=data.as_is_folder,
        excluded_paths=data.exclude,
        profile_overrides=data.profile_overrides,
    )
    db.add(offload)
    nas_mount = ""
    if any(d.kind == "nas" for d in data.destinations):
        nas_mount = require_mount(db, station.id, project.storage_root)
    for destination in data.destinations:
        db.add(_destination(offload, project, nas_mount, destination))
    db.flush()
    after = {
        "roll": roll.name,
        "layout": data.layout.value,
        "files": data.file_count,
        "bytes": data.bytes,
        "overrides": len(data.profile_overrides),
    }
    audit.record(db, principal.actor, "offload.start", offload, audit.Change(after=after))
    return offload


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


def _roll_for(db: Session, actor: Actor, project: Project, name: str, data: OffloadStart) -> Roll:
    """Find or create the roll; refuse a second offload of a secured roll or a reused card."""
    roll = db.scalar(select(Roll).where(Roll.project_id == project.id, Roll.name == name))
    if data.volume_uuid:
        _ensure_card_not_elsewhere(db, project, data.volume_uuid, name)
    if roll is None:
        create = RollCreate(
            name=name,
            card_format=CardFormat.GENERIC,  # replaced by the detected format at commit
            camera_uuid=data.camera_uuid,
            shoot_day_uuid=data.shoot_day_uuid,
            volume_name=data.volume_name,
            volume_uuid=data.volume_uuid,
        )
        return rolls.create_roll(db, actor, project.uuid, create)
    done = select(Offload.id).where(
        Offload.roll_id == roll.id, Offload.status == OffloadStatus.COMPLETED
    )
    if not data.reoffload and db.scalar(done) is not None:
        raise AppError(
            409,
            "roll_already_offloaded",
            f"Roll {roll.name} already has a completed offload. "
            "Send reoffload=true to offload it again.",
            {"roll": roll.uuid},
        )
    return roll


def _ensure_card_not_elsewhere(db: Session, project: Project, volume_uuid: str, name: str) -> None:
    other = db.scalar(
        select(Roll).where(
            Roll.project_id == project.id, Roll.volume_uuid == volume_uuid, Roll.name != name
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
    offload: Offload, project: Project, nas_mount: str, request: DestinationRequest
) -> OffloadDestination:
    """NAS: the project folder on its storage root. Shuttle: `<volume>/<project code>`."""
    if request.kind == "nas":
        relative = project.root_path
        absolute = f"{nas_mount.rstrip('/')}/{project.root_path}"
    else:
        volume = (request.volume_path or "").rstrip("/")
        relative = f"shuttle:{volume.rsplit('/', 1)[-1]}/{project.code}"
        absolute = f"{volume}/{project.code}"
    return OffloadDestination(
        offload=offload,
        label=request.label,
        destination_path=relative,
        absolute_destination_path=absolute,
    )
