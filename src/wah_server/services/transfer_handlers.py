"""What each wah-copyd event does to a copy job (dev-docs/03 §4-5, Flagging failures)."""

from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import (
    AssetFile,
    CopyJob,
    DestinationState,
    IssueKind,
    OffloadStatus,
    Severity,
)
from wah_server.services import copy_destinations
from wah_server.services.copy_job_status import RETRYABLE, RUNNING, transition
from wah_server.services.issues import IssueSpec, auto_clear, raise_issue
from wah_server.services.offload_actions import stop
from wah_server.services.offload_status import recompute_card
from wah_server.services.reconcile import FAILURE_KINDS

Payload = dict[str, Any]
S = OffloadStatus


def is_index_run(job: CopyJob, payload: Payload) -> bool:
    """The wah-copyd job that only checksums a job's in-place files, next to the one that
    copies. If there is nothing to copy it is the only one, and counts as the job itself."""
    if job.planned_file_count == 0:
        return False
    if payload.get("mode") == "index":
        return True
    return job.copyd_job_id is not None and payload.get("jobId") != job.copyd_job_id


def on_accepted(db: Session, job: CopyJob, payload: Payload) -> None:
    if payload.get("mode") == "index" and job.planned_file_count:
        return
    copyd_id = str(payload["jobId"])
    job.copyd_job_id = copyd_id
    copy_destinations.attach(job, copyd_id, list(payload.get("destinations") or []))
    auto_clear(db, job, {IssueKind.NOT_STARTED})
    if job.status in {S.PENDING, S.NOT_STARTED} | RETRYABLE:
        transition(job, S.QUEUED)
    recompute_card(db, job.offload)


def on_state(db: Session, job: CopyJob, payload: Payload) -> None:
    if is_index_run(job, payload):
        return
    state = payload.get("state")
    if state == "running" and job.status in RUNNING:
        transition(job, S.COPYING)
    elif state == "suspended" and job.status in RUNNING:
        transition(job, S.SUSPENDED)
    elif state == "cancelled" and job.status in RUNNING | {S.PENDING, S.NOT_STARTED}:
        _cancel(db, job)


def _cancel(db: Session, job: CopyJob) -> None:
    """A cancel sends no job.completed and no transfer log: the job ends here."""
    if stop(db, job.offload, [job]):
        return
    # A warning, not an error: someone chose to stop it, and an open error on a final
    # job would hold its card at has_issues for good.
    message = "The copy job was cancelled in wah-copyd before it finished"
    raise_issue(db, job, IssueSpec(IssueKind.TRANSFER_CANCELED, Severity.WARNING, message))
    recompute_card(db, job.offload)


def on_completed(db: Session, job: CopyJob, payload: Payload) -> None:
    """Destination outcomes; the reconcile itself waits for the transfer log."""
    if is_index_run(job, payload):
        return
    copyd_id = str(payload["jobId"])
    copy_destinations.attach(job, copyd_id, list(payload.get("destinations") or []))
    if payload.get("state") == "completed":
        return
    for destination in copy_destinations.for_run(job, copyd_id).values():
        if destination.state is not DestinationState.COMPLETED:
            message = f"{destination.label}: the copy job ended {payload.get('state')}"
            spec = IssueSpec(IssueKind.TRANSFER_FAILED, Severity.ERROR, message, destination)
            raise_issue(db, job, spec)


def on_file_failed(db: Session, job: CopyJob, payload: Payload) -> None:
    """Raised live, during the copy, so the launcher can show it straight away."""
    media = db.scalar(
        select(AssetFile).where(
            AssetFile.offload_id == job.offload_id,
            AssetFile.card_relative_path == payload.get("path"),
        )
    )
    kind = FAILURE_KINDS.get(str(payload.get("failureKind")), IssueKind.VERIFICATION_ISSUE)
    message = f"{payload.get('path')}: {payload.get('error') or kind.value}"
    raise_issue(
        db,
        job,
        IssueSpec(
            kind, Severity.ERROR, message, media=media, details={"attempt": payload.get("attempt")}
        ),
    )


def on_volume_removed(db: Session, job: CopyJob, payload: Payload) -> None:
    role = payload.get("role", "a")
    message = f"The {role} volume {payload.get('volumePath')} was removed during the copy"
    raise_issue(db, job, IssueSpec(IssueKind.VOLUME_REMOVED, Severity.ERROR, message))
    if job.status in RUNNING:
        transition(job, S.SUSPENDED)
    recompute_card(db, job.offload)


def on_metadata_ready(db: Session, job: CopyJob, payload: Payload) -> None:
    """Stored only; the launcher uploads the metadata file."""


HANDLERS: dict[str, Callable[[Session, CopyJob, Payload], None]] = {
    "job.accepted": on_accepted,
    "job.state": on_state,
    "job.completed": on_completed,
    "file.failed": on_file_failed,
    "volume.removed": on_volume_removed,
    "metadata.ready": on_metadata_ready,
}
