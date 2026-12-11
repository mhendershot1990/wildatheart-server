"""Resolve job, item and step status: the transition tables (dev-docs/02 Resolve job)."""

from typing import Any

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    JobItemStatus,
    ResolveJob,
    ResolveJobItem,
    ResolveJobStatus,
    StepStatus,
)

J = ResolveJobStatus
JOB_ALLOWED: dict[ResolveJobStatus, set[ResolveJobStatus]] = {
    J.QUEUED: {J.CLAIMED, J.CANCELED},
    # Back to queued only when the lease sweeper takes the job off a silent worker.
    J.CLAIMED: {J.RUNNING, J.QUEUED, J.FAILED, J.CANCELED},
    J.RUNNING: {J.COMPLETED, J.COMPLETED_WITH_ERRORS, J.FAILED, J.QUEUED, J.CANCELED},
    J.COMPLETED: set(),
    J.COMPLETED_WITH_ERRORS: set(),
    J.FAILED: set(),
    J.CANCELED: set(),
}
ACTIVE = {J.CLAIMED, J.RUNNING}
FINISHED = {J.COMPLETED, J.COMPLETED_WITH_ERRORS, J.FAILED, J.CANCELED}

IS = JobItemStatus
ITEM_ALLOWED: dict[JobItemStatus, set[JobItemStatus]] = {
    IS.QUEUED: {IS.RUNNING, IS.COMPLETED, IS.FAILED, IS.SKIPPED},
    IS.RUNNING: {IS.COMPLETED, IS.FAILED, IS.SKIPPED, IS.QUEUED},
    IS.FAILED: {IS.QUEUED},  # a requeued job tries its failed items again
    IS.COMPLETED: set(),
    IS.SKIPPED: set(),
}
ITEM_OPEN = {IS.QUEUED, IS.RUNNING}

S = StepStatus
STEP_ALLOWED: dict[StepStatus, set[StepStatus]] = {
    S.PENDING: {S.RUNNING, S.COMPLETED, S.FAILED, S.SKIPPED},
    S.RUNNING: {S.COMPLETED, S.FAILED, S.SKIPPED, S.PENDING},
    S.FAILED: {S.PENDING},
    S.COMPLETED: {S.PENDING},  # a requeued job runs every step again
    S.SKIPPED: {S.PENDING},
}


def _illegal(what: str, before: str, after: str) -> AppError:
    return AppError(409, "illegal_transition", f"A {what} can't go from {before} to {after}.")


def transition(job: ResolveJob, to: ResolveJobStatus) -> bool:
    """Move a job along its lifecycle; same state is a no-op, anything else illegal is 409."""
    if job.status is to:
        return False
    if to not in JOB_ALLOWED[job.status]:
        raise _illegal("Resolve job", job.status.value, to.value)
    job.status = to
    if to is J.RUNNING and job.started_at is None:
        job.started_at = utcnow()
    if to in FINISHED:
        job.completed_at = utcnow()
        job.lease_expires_at = None
    return True


def item_transition(item: ResolveJobItem, to: JobItemStatus) -> bool:
    """Move a job item along its lifecycle (same rules as jobs)."""
    if item.status is to:
        return False
    if to not in ITEM_ALLOWED[item.status]:
        raise _illegal("job item", item.status.value, to.value)
    item.status = to
    return True


def step_transition(step: dict[str, Any], to: StepStatus) -> None:
    """Move one entry of a job's `steps` along its lifecycle."""
    before = StepStatus(step["status"])
    if before is to:
        return
    if to not in STEP_ALLOWED[before]:
        raise _illegal("job step", before.value, to.value)
    step["status"] = to.value
