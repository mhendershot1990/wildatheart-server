"""The media path a workstation's Resolve used on its first load of a cloud project.

Resolve only honours the media path and sync mode on a machine's first load, so a later job
that needs a different path there would silently use the old one (dev-docs/10).
"""

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import ResolveJob, ResolveProject, Workstation
from wah_server.services import audit
from wah_server.services.common import get_by_uuid


def first_load(db: Session, reference: ResolveProject, workstation_id: int | None) -> str | None:
    """The media path of the first load there, or None if it was never loaded."""
    if workstation_id is None:
        return None
    load = db.get_one(Workstation, workstation_id).cloud_loads.get(reference.uuid)
    return None if load is None else load["media_path"]


def record_first_load(db: Session, job: ResolveJob, workstation_id: int, media_path: str) -> None:
    """Remember the job's load of its Resolve project, unless there was an earlier one."""
    station = db.get_one(Workstation, workstation_id)
    load = {"media_path": media_path, "job": job.uuid}
    station.cloud_loads = {job.resolve_project.uuid: load, **station.cloud_loads}


def forget_first_load(
    db: Session, actor: Actor, workstation_uuid: str, reference_uuid: str
) -> None:
    """Forget a workstation's first load of a cloud project, after it was removed from that
    machine's Resolve, so the next load sets the media path again."""
    station = get_by_uuid(db, Workstation, workstation_uuid)
    reference = get_by_uuid(db, ResolveProject, reference_uuid)
    load = station.cloud_loads.get(reference.uuid)
    if load is None:
        return
    before = {"resolve_project": reference.key, "media_path": load["media_path"]}
    station.cloud_loads = {k: v for k, v in station.cloud_loads.items() if k != reference.uuid}
    db.flush()
    audit.record(db, actor, "workstation.cloud_load.forget", station, audit.Change(before=before))
