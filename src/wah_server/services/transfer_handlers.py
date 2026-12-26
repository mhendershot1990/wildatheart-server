"""What each wah-copyd event does to an offload (dev-docs/03 §4-5, Flagging failures)."""

from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import (
    AssetFile,
    DestinationState,
    IssueKind,
    Offload,
    OffloadStatus,
    Severity,
)
from wah_server.services import copy_destinations
from wah_server.services.issues import IssueSpec, auto_clear, raise_issue
from wah_server.services.offload_actions import stop
from wah_server.services.offload_reopen import SETTLED, forget_copy_job
from wah_server.services.offload_status import RUNNING, recompute_card, transition
from wah_server.services.reconcile import FAILURE_KINDS

Payload = dict[str, Any]
S = OffloadStatus


def is_from_past_attempt(offload: Offload, job_id: str | None) -> bool:
    """A wah-copyd job of an earlier attempt at this card: nothing it says counts any more."""
    if job_id and offload.status is S.REGISTERING:
        forget_copy_job(offload, job_id)  # this attempt has no job yet
    return job_id in offload.past_copy_job_ids


def is_index_job(offload: Offload, payload: Payload) -> bool:
    """The in-place index job of an offload (its copy job is the one with destinations)."""
    if payload.get("mode") == "index":
        return True
    job_id = payload.get("jobId")
    return offload.copy_job_id is not None and job_id != offload.copy_job_id


def on_accepted(db: Session, offload: Offload, payload: Payload) -> None:
    if payload.get("mode") == "index":
        return
    job_id = str(payload["jobId"])
    if offload.status in SETTLED and offload.copy_job_id not in {None, job_id}:
        forget_copy_job(offload, job_id)  # of an attempt withdrawn before this arrived
        return
    offload.copy_job_id = job_id
    copy_destinations.attach(offload, job_id, list(payload.get("destinations") or []))
    auto_clear(db, offload, {IssueKind.NOT_STARTED})
    if offload.status in {S.PENDING, S.NOT_STARTED, S.FAILED, S.COMPLETED_WITH_WARNINGS}:
        transition(offload, S.QUEUED)
    recompute_card(db, offload)


def on_state(db: Session, offload: Offload, payload: Payload) -> None:
    if is_index_job(offload, payload):
        return
    state = payload.get("state")
    if state == "running" and offload.status in RUNNING:
        transition(offload, S.COPYING)
    elif state == "suspended" and offload.status in RUNNING:
        transition(offload, S.SUSPENDED)
    elif state == "cancelled" and offload.status in RUNNING | {S.PENDING, S.NOT_STARTED}:
        _cancel(db, offload)


def _cancel(db: Session, offload: Offload) -> None:
    """A cancel sends no job.completed and no transfer log: the offload ends here."""
    if stop(db, offload):
        return
    # A warning, not an error: someone chose to stop it, and an open error on a final
    # offload would hold its card at has_issues for good.
    message = "The copy job was cancelled in wah-copyd before it finished"
    raise_issue(db, offload, IssueSpec(IssueKind.TRANSFER_CANCELED, Severity.WARNING, message))
    recompute_card(db, offload)


def on_completed(db: Session, offload: Offload, payload: Payload) -> None:
    """Destination outcomes; the reconcile itself waits for the transfer log."""
    if is_index_job(offload, payload):
        return
    job_id = str(payload["jobId"])
    copy_destinations.attach(offload, job_id, list(payload.get("destinations") or []))
    if payload.get("state") == "completed":
        return
    for destination in copy_destinations.for_job(offload, job_id).values():
        if destination.state is not DestinationState.COMPLETED:
            message = f"{destination.label}: the copy job ended {payload.get('state')}"
            spec = IssueSpec(IssueKind.TRANSFER_FAILED, Severity.ERROR, message, destination)
            raise_issue(db, offload, spec)


def on_file_failed(db: Session, offload: Offload, payload: Payload) -> None:
    """Raised live, during the copy, so the launcher can show it straight away."""
    media = db.scalar(
        select(AssetFile).where(
            AssetFile.offload_id == offload.id,
            AssetFile.card_relative_path == payload.get("path"),
        )
    )
    kind = FAILURE_KINDS.get(str(payload.get("failureKind")), IssueKind.VERIFICATION_ISSUE)
    message = f"{payload.get('path')}: {payload.get('error') or kind.value}"
    raise_issue(
        db,
        offload,
        IssueSpec(
            kind, Severity.ERROR, message, media=media, details={"attempt": payload.get("attempt")}
        ),
    )


def on_volume_removed(db: Session, offload: Offload, payload: Payload) -> None:
    role = payload.get("role", "a")
    message = f"The {role} volume {payload.get('volumePath')} was removed during the copy"
    raise_issue(db, offload, IssueSpec(IssueKind.VOLUME_REMOVED, Severity.ERROR, message))
    if offload.status in RUNNING:
        transition(offload, S.SUSPENDED)
    recompute_card(db, offload)


def on_metadata_ready(db: Session, offload: Offload, payload: Payload) -> None:
    """Stored only; the launcher uploads the metadata file to /clip-metadata."""


HANDLERS: dict[str, Callable[[Session, Offload, Payload], None]] = {
    "job.accepted": on_accepted,
    "job.state": on_state,
    "job.completed": on_completed,
    "file.failed": on_file_failed,
    "volume.removed": on_volume_removed,
    "metadata.ready": on_metadata_ready,
}
