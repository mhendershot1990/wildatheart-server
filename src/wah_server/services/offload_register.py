"""Registering an offload: the card, its camera and day, its destinations (dev-docs/03 §2)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor, Principal
from wah_server.errors import AppError
from wah_server.models import (
    AssetFile,
    Offload,
    OffloadDestination,
    OffloadLayout,
    Project,
    Workstation,
)
from wah_server.schemas.offloads import DestinationRequest, OffloadStart
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.offload_edit import ensure_folder_fits_layout
from wah_server.services.offload_reopen import reopen
from wah_server.services.offload_templates import usable_template
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_tags import ensure_usable, stored
from wah_server.services.project_guard import ensure_active
from wah_server.services.roll_names import derived_roll_name
from wah_server.services.shoot_columns import camera_columns, day_columns, put_on_card
from wah_server.services.workstation_mounts import require_mount


def start_offload(db: Session, principal: Principal, data: OffloadStart) -> Offload:
    """Register the card (or reopen it for a new attempt), with its destinations."""
    project = get_by_uuid(db, Project, data.project)
    ensure_active(project)
    station = _workstation(db, principal.actor)
    template = usable_template(db, project, data.template)
    layout = data.layout or (template.layout if template else OffloadLayout.RULES)
    if layout is OffloadLayout.RULES and data.roll_name is None:
        raise AppError(422, "roll_name_required", "Layout rules needs a roll name.")
    name = data.roll_name or derived_roll_name(
        db, project, data.volume_name, data.volume_uuid, data.source_root
    )
    ensure_usable(db, project, layout, data.tags)
    offload = _card(db, project, station, name, data)
    offload.workstation_id = station.id
    offload.started_by_user_id = principal.actor.user_id
    offload.template = template
    offload.layout = layout
    _apply_request(offload, data)
    ensure_folder_fits_layout(offload)
    db.flush()
    _assign(db, offload, data)
    _add_destinations(db, offload, station, data.destinations)
    after = {
        "roll": offload.name,
        "attempt": offload.attempt,
        "template": template.key if template else None,
        "layout": layout.value,
        "files": data.file_count,
        "bytes": data.bytes,
        "tags": len(data.tags),
    }
    audit.record(db, principal.actor, "offload.start", offload, audit.Change(after=after))
    return offload


def _apply_request(offload: Offload, data: OffloadStart) -> None:
    offload.source_root = data.source_root
    offload.is_reoffload = data.reoffload
    offload.expected_file_count = data.file_count
    offload.expected_bytes = data.bytes
    offload.as_is_folder = data.as_is_folder
    offload.excluded_paths = data.exclude
    offload.tags = stored(data.tags)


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


def _workstation(db: Session, actor: Actor) -> Workstation:
    if actor.workstation_id is None:
        raise AppError(422, "workstation_required", "Send X-WAH-Workstation with offloads.")
    return db.get_one(Workstation, actor.workstation_id)


def _card(
    db: Session, project: Project, station: Workstation, name: str, data: OffloadStart
) -> Offload:
    """The card's one row in the project: new, or reopened for the next attempt."""
    if data.volume_uuid:
        _ensure_card_not_elsewhere(db, project, data.volume_uuid, name)
    offload = db.scalar(
        select(Offload).where(Offload.project_id == project.id, Offload.name == name)
    )
    if offload is not None:
        reopen(db, offload, station, confirmed=data.reoffload)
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
