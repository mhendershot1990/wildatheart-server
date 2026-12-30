"""A workstation setting itself up from its launcher or Resolve plugin (dev-docs/03)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import Workstation
from wah_server.schemas.admin import WorkstationCreate, WorkstationRegister
from wah_server.services import audit
from wah_server.services.workstations import AUDITED_FIELDS, create_workstation


def own_workstation(db: Session, actor: Actor) -> Workstation:
    """The calling workstation (X-WAH-Workstation); 422 without the header."""
    if actor.workstation_id is None:
        raise AppError(422, "workstation_required", "Send X-WAH-Workstation.")
    return db.get_one(Workstation, actor.workstation_id)


def register_own(db: Session, actor: Actor, data: WorkstationRegister) -> Workstation:
    """Find the calling workstation, by its id or else its hostname, or add it."""
    same_name = db.scalar(select(Workstation).where(Workstation.hostname == data.hostname))
    if actor.workstation_id is not None:
        station = own_workstation(db, actor)
    else:
        station = same_name or create_workstation(db, actor, WorkstationCreate(**data.model_dump()))
    before = audit.snapshot(station, AUDITED_FIELDS)
    station.uses_launcher = True
    # A renamed Mac: another one may take its old hostname.
    if same_name is None:
        station.hostname = data.hostname
    db.flush()
    change = audit.diff(before, audit.snapshot(station, AUDITED_FIELDS))
    if change.after:
        audit.record(db, actor, "workstation.register", station, change)
    return station
