"""Copy job status: the transition table, and the offload's status that adds them up
(dev-docs/02 lifecycles)."""

from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import CopyJob, Offload, OffloadStatus, Severity
from wah_server.services import event_feed
from wah_server.services.issues import open_counts

S = OffloadStatus
RUNNING = {S.QUEUED, S.COPYING, S.SUSPENDED, S.STALLED}
SETTLED = {S.COMPLETED, S.COMPLETED_WITH_WARNINGS, S.FAILED, S.CANCELED}
RETRYABLE = {S.FAILED, S.COMPLETED_WITH_WARNINGS}
ALLOWED: dict[OffloadStatus, set[OffloadStatus]] = {
    S.REGISTERING: {S.PENDING, S.CANCELED},
    S.PENDING: {S.QUEUED, S.NOT_STARTED, S.CANCELED},
    S.NOT_STARTED: {S.QUEUED, S.CANCELED},
    S.QUEUED: {S.COPYING, S.SUSPENDED, S.STALLED, S.RECONCILING, S.CANCELED},
    S.COPYING: {S.SUSPENDED, S.STALLED, S.RECONCILING, S.CANCELED},
    S.SUSPENDED: {S.COPYING, S.RECONCILING, S.CANCELED},
    S.STALLED: {S.COPYING, S.RECONCILING, S.CANCELED},
    S.RECONCILING: {S.COMPLETED, S.COMPLETED_WITH_WARNINGS, S.FAILED},
    S.FAILED: {S.COPYING, S.QUEUED, S.COMPLETED, S.COMPLETED_WITH_WARNINGS},
    S.COMPLETED_WITH_WARNINGS: {S.COPYING, S.QUEUED, S.COMPLETED},
    S.COMPLETED: set(),
    S.CANCELED: set(),
}
# An offload shows the first of these that any of its jobs is in.
SHOWN_FIRST = (
    S.REGISTERING,
    S.STALLED,
    S.COPYING,
    S.SUSPENDED,
    S.RECONCILING,
    S.QUEUED,
    S.NOT_STARTED,
    S.PENDING,
    S.FAILED,
    S.COMPLETED_WITH_WARNINGS,
    S.COMPLETED,
    S.CANCELED,
)


def transition(job: CopyJob, to: OffloadStatus) -> bool:
    """Move a job along its lifecycle; same state is a no-op, anything else illegal is 409."""
    if job.status is to:
        return False
    if to not in ALLOWED[job.status]:
        raise AppError(
            409,
            "illegal_transition",
            f"A copy job can't go from {job.status.value} to {to.value}.",
        )
    job.status = to
    if to is S.COPYING and job.started_at is None:
        job.started_at = utcnow()
    if to in {S.COMPLETED, S.CANCELED}:
        job.completed_at = utcnow()
    recompute_offload(job.offload)
    return True


def recompute_offload(offload: Offload) -> None:
    """The offload's status from its jobs'; without any it is being registered."""
    found = {job.status for job in offload.jobs}
    offload.status = next((s for s in SHOWN_FIRST if s in found), S.REGISTERING)
    event_feed.offload_changed(offload)


def settle_job(db: Session, job: CopyJob) -> None:
    """After reconcile: completed, completed with warnings, or failed — by its open issues."""
    counts = open_counts(db, job)
    if job.status is not S.RECONCILING:
        transition(job, S.RECONCILING)
    if counts[Severity.ERROR]:
        transition(job, S.FAILED)
    elif counts[Severity.WARNING]:
        transition(job, S.COMPLETED_WITH_WARNINGS)
    else:
        transition(job, S.COMPLETED)
