"""Receiving a wah-transfer-log/1 in pages and finishing the reconcile (dev-docs/03 §5-6)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    CopyStatus,
    DestinationState,
    FileRole,
    IssueKind,
    MediaFile,
    Offload,
    OffloadStatus,
    PlanState,
    Severity,
)
from wah_server.schemas.transfers import LogPageResult, TransferLogPage
from wah_server.services import copy_destinations
from wah_server.services.common import get_by_uuid
from wah_server.services.file_status import recompute_clips, recompute_files
from wah_server.services.issues import IssueSpec, auto_clear, raise_issue
from wah_server.services.offload_actions import resolve_retried
from wah_server.services.offload_register import record_page
from wah_server.services.offload_status import RUNNING, recompute_roll, settle_offload
from wah_server.services.reconcile import JobContext, reconcile_lines

SCHEMA = "wah-transfer-log/1"
CLEARED_BY_SUCCESS = {IssueKind.STALLED, IssueKind.NOT_STARTED, IssueKind.VOLUME_REMOVED}


def add_page(db: Session, uuid: str, page: TransferLogPage) -> LogPageResult:
    """Reconcile one page; the page holding the summary line finishes the offload."""
    offload = get_by_uuid(db, Offload, uuid)
    if offload.committed_at is None:
        raise AppError(409, "offload_not_committed", "Commit the manifest first.")
    stream = f"transfer_log:{page.job_id}:{copy_destinations.attempt_number(offload)}"
    if not record_page(db, offload, stream, page.page, len(page.lines)):
        return "duplicate"
    header = next((line for line in page.lines if "schema" in line), None)
    if header is not None:
        _apply_header(offload, page.job_id, header)
    job = JobContext(
        job_id=page.job_id,
        is_index=page.job_id != offload.copy_job_id,
        destinations=copy_destinations.for_job(offload, page.job_id),
    )
    files = [line for line in page.lines if isinstance(line.get("path"), str)]
    touched = reconcile_lines(db, offload, job, files)
    recompute_files(db, touched, offload.project.required_copies)
    if any("summary" in line for line in page.lines):
        _finish(db, offload, job)
        return "reconciled"
    return "stored"


def _apply_header(offload: Offload, job_id: str, header: dict[str, Any]) -> None:
    if header.get("schema") != SCHEMA:
        raise AppError(
            422, "unknown_transfer_log", f"Expected {SCHEMA}, got {header.get('schema')}."
        )
    if header.get("mode") == "offload" and offload.copy_job_id is None:
        offload.copy_job_id = job_id  # the log beat the job.accepted event here
    copy_destinations.attach(offload, job_id, list(header.get("destinations") or []))


def _finish(db: Session, offload: Offload, job: JobContext) -> None:
    """Planned files the log never confirmed are missing (or failed, if the job failed)."""
    now = utcnow()
    for destination in job.destinations.values():
        destination.transfer_log_received_at = now
    job_ok = all(d.state is DestinationState.COMPLETED for d in job.destinations.values())
    for media in _unconfirmed(db, offload, job):
        _settle_unconfirmed(db, offload, media, job_ok)
    recompute_clips(db, offload.roll)
    if not job.is_index and (offload.status in RUNNING | {OffloadStatus.RECONCILING}):
        if job_ok:
            auto_clear(db, offload, CLEARED_BY_SUCCESS)
            resolve_retried(db, offload)
        settle_offload(db, offload)
    recompute_roll(db, offload.roll)


def _unconfirmed(db: Session, offload: Offload, job: JobContext) -> list[MediaFile]:
    waiting = CopyStatus.PENDING_INDEX if job.is_index else CopyStatus.EXPECTED
    state = PlanState.IN_PLACE if job.is_index else PlanState.PLANNED
    return list(
        db.scalars(
            select(MediaFile).where(
                MediaFile.offload_id == offload.id,
                MediaFile.plan_state == state,
                MediaFile.copy_status == waiting,
            )
        )
    )


def _settle_unconfirmed(db: Session, offload: Offload, media: MediaFile, job_ok: bool) -> None:
    if not job_ok:
        media.copy_status = CopyStatus.FAILED  # the transfer_failed issue covers it
        return
    media.copy_status = CopyStatus.MISSING
    severity = Severity.WARNING if media.role is FileRole.SYSTEM else Severity.ERROR
    message = f"{media.card_relative_path} is in the manifest but wasn't copied"
    raise_issue(db, offload, IssueSpec(IssueKind.MISSING_FILE, severity, message, media=media))
