"""The Resolve queue: unfinished jobs in the order they run, which the user can change.

There is one order for every machine; each machine runs the jobs meant for it, one at a time.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models import JobTarget, ResolveJob, ResolveJobStatus, Workstation
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.resolve_job_status import FINISHED
from wah_server.services.resolve_jobs import ensure_may_change


def list_queue(db: Session, workstation_uuid: str | None) -> list[ResolveJob]:
    """Unfinished jobs, next one first; with a workstation, only those it may run."""
    stmt = select(ResolveJob).where(ResolveJob.status.not_in(FINISHED))
    if workstation_uuid is not None:
        station = get_by_uuid(db, Workstation, workstation_uuid)
        mine = (ResolveJob.target_workstation_id == station.id) | (
            ResolveJob.claimed_by_workstation_id == station.id
        )
        if station.is_render_node:
            unclaimed = ResolveJob.claimed_by_workstation_id.is_(None)
            mine |= (ResolveJob.target == JobTarget.ANY_RENDER_NODE) & unclaimed
        stmt = stmt.where(mine)
    return list(db.scalars(stmt.order_by(ResolveJob.queue_position, ResolveJob.id)))


def next_position(db: Session) -> int:
    """The place after the last job in the queue."""
    last = select(func.max(ResolveJob.queue_position))
    return (db.scalar(last.where(ResolveJob.status.not_in(FINISHED))) or 0) + 1


def move_job(db: Session, principal: Principal, uuid: str, before_uuid: str | None) -> ResolveJob:
    """Put a queued job in front of another one, or at the end."""
    job = _queued(db, uuid)
    ensure_may_change(principal, job)
    before = _queued(db, before_uuid) if before_uuid else None
    if before is job:
        return job
    order = [other for other in list_queue(db, None) if other is not job]
    order.insert(order.index(before) if before else len(order), job)
    old = job.queue_position
    for position, other in enumerate(order, start=1):
        other.queue_position = position
    db.flush()
    change = audit.Change({"queue_position": old}, {"queue_position": job.queue_position})
    audit.record(db, principal.actor, "resolve_job.move", job, change)
    return job


def _queued(db: Session, uuid: str) -> ResolveJob:
    job = get_by_uuid(db, ResolveJob, uuid)
    if job.status is not ResolveJobStatus.QUEUED:
        raise AppError(409, "job_not_queued", f"The job is {job.status.value}, not waiting.")
    return job
