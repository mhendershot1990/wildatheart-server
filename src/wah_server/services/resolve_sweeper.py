"""The Resolve job lease sweeper, run with the watchdog every minute (dev-docs/03).

A worker that stops heartbeating (Resolve crashed, the machine slept) loses its job when
the lease runs out: it goes back to the queue, or fails after `max_attempts`.
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from wah_server.auth.principal import Actor
from wah_server.models import JobItemStatus, ResolveJob, ResolveJobStatus, StepStatus
from wah_server.services import audit
from wah_server.services.resolve_job_status import (
    ACTIVE,
    ITEM_OPEN,
    item_transition,
    step_transition,
    transition,
)

SWEEPER = Actor.system("resolve-sweeper")


def sweep_leases(db: Session, now: datetime) -> int:
    """Requeue or fail every claimed/running job whose lease has expired."""
    expired = db.scalars(
        select(ResolveJob).where(ResolveJob.status.in_(ACTIVE), ResolveJob.lease_expires_at < now)
    ).all()
    for job in expired:
        if job.attempts < job.max_attempts:
            _requeue(job)
        else:
            _fail(job)
        change = audit.Change(after={"status": job.status.value, "attempts": job.attempts})
        audit.record(db, SWEEPER, "resolve_job.lease_expired", job, change)
    return len(expired)


def _requeue(job: ResolveJob) -> None:
    """Back to the queue; the next worker runs every step again (imports are reused)."""
    transition(job, ResolveJobStatus.QUEUED)
    job.claimed_by_workstation_id = None
    job.claimed_by_user_id = None
    job.lease_expires_at = None
    job.current_step = None
    for item in job.items:
        if item.status in ITEM_OPEN or item.status is JobItemStatus.FAILED:
            item_transition(item, JobItemStatus.QUEUED)
            item.progress = None
    for step in job.steps:
        step_transition(step, StepStatus.PENDING)
    flag_modified(job, "steps")


def _fail(job: ResolveJob) -> None:
    job.error = f"lease expired after {job.attempts} attempts"
    transition(job, ResolveJobStatus.FAILED)
    for item in job.items:
        if item.status in ITEM_OPEN:
            item_transition(item, JobItemStatus.FAILED)
