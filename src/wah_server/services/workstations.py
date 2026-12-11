"""Registering workstations (dev-docs/07 Register each workstation)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import Workstation
from wah_server.schemas.admin import WorkstationCreate, WorkstationUpdate
from wah_server.services import audit
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.workstation_mounts import mirror_primary

AUDITED_FIELDS = ["hostname", "display_name", "os", "nas_mount_path", "is_render_node"]


def list_workstations(db: Session) -> list[Workstation]:
    """Every registered workstation, by display name."""
    return list(db.scalars(select(Workstation).order_by(Workstation.display_name)))


def create_workstation(db: Session, actor: Actor, data: WorkstationCreate) -> Workstation:
    """Register a workstation; its NAS mount path becomes its `primary` mount."""
    if db.scalar(select(Workstation.id).where(Workstation.hostname == data.hostname)):
        raise AppError(409, "hostname_taken", "A workstation with that hostname exists.")
    workstation = Workstation(**data.model_dump())
    db.add(workstation)
    db.flush()
    mirror_primary(db, workstation)
    after = audit.snapshot(workstation, AUDITED_FIELDS)
    audit.record(db, actor, "workstation.create", workstation, audit.Change(after=after))
    return workstation


def update_workstation(
    db: Session, actor: Actor, uuid: str, data: WorkstationUpdate, expected_version: int | None
) -> Workstation:
    workstation = get_by_uuid(db, Workstation, uuid)
    ensure_version(workstation, expected_version)
    before = audit.snapshot(workstation, AUDITED_FIELDS)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(workstation, field, value)
    db.flush()
    if data.nas_mount_path is not None:
        mirror_primary(db, workstation)
    change = audit.diff(before, audit.snapshot(workstation, AUDITED_FIELDS))
    audit.record(db, actor, "workstation.update", workstation, change)
    return workstation


def workstation_id_for(db: Session, uuid: str | None) -> int | None:
    """Internal id for an X-WAH-Workstation header value; 400 if it is unknown."""
    if uuid is None:
        return None
    workstation_id = db.scalar(select(Workstation.id).where(Workstation.uuid == uuid))
    if workstation_id is None:
        raise AppError(400, "unknown_workstation", "X-WAH-Workstation is not registered.")
    return workstation_id
