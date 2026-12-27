"""Receiving a wah-transfer-log/1 in pages and finishing the reconcile (dev-docs/03 §5-6)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    AssetFile,
    CopyJob,
    CopyStatus,
    DestinationState,
    FileRole,
    InboxKind,
    IssueKind,
    OffloadStatus,
    Severity,
)
from wah_server.schemas.transfers import LogPageResult, TransferLogPage
from wah_server.services import copy_destinations
from wah_server.services.common import get_by_uuid
from wah_server.services.copy_job_status import RETRYABLE, RUNNING, settle_job, transition
from wah_server.services.file_status import recompute_assets, recompute_files
from wah_server.services.issues import IssueSpec, auto_clear, raise_issue
from wah_server.services.job_files import in_job, none_copied
from wah_server.services.offload_actions import resolve_retried
from wah_server.services.offload_status import recompute_card
from wah_server.services.reconcile import Run, reconcile_lines
from wah_server.services.upload_streams import PageRef, digest, record_page, stream_for
from wah_server.services.verified_copies import restore_verified

SCHEMA = "wah-transfer-log/1"
EARLY = {OffloadStatus.PENDING, OffloadStatus.NOT_STARTED}
SETTLES = RUNNING | {OffloadStatus.RECONCILING} | RETRYABLE | EARLY
CLEARED_BY_SUCCESS = {IssueKind.STALLED, IssueKind.NOT_STARTED, IssueKind.VOLUME_REMOVED}


def add_page(db: Session, uuid: str, page: TransferLogPage) -> LogPageResult:
    """Reconcile one page; the page holding the summary line finishes the copy job."""
    job = get_by_uuid(db, CopyJob, uuid)
    if job.committed_at is None:
        raise AppError(409, "offload_not_committed", "Commit the manifest first.")
    if not job.is_current:
        return "duplicate"  # a late log of an earlier attempt
    header = next((line for line in page.lines if "schema" in line), None)
    stream = _stream(db, job, page.job_id, header)
    if not record_page(db, job.offload, PageRef(InboxKind.TRANSFER_LOG, stream, page.page)):
        return "duplicate"
    if header is not None:
        _apply_header(job, page.job_id, header)
    run = Run(
        job=job,
        is_index=page.job_id != job.copyd_job_id or job.planned_file_count == 0,
        destinations=copy_destinations.for_run(job, page.job_id),
    )
    # What this job didn't touch is another job's, or skipped.
    file_lines = [line for line in page.lines if "path" in line]
    files = [line for line in file_lines if line.get("state") in {"done", "failed"}]
    touched = reconcile_lines(db, run, files)
    recompute_files(db, touched, job.offload.project.required_copies)
    if any("summary" in line for line in page.lines):
        _finish(db, run)
        return "reconciled"
    return "stored"


def _stream(db: Session, job: CopyJob, copyd_id: str, header: dict[str, Any] | None) -> str:
    """One stream per run of a job: wah-copyd's `retry` reruns the same job id, so the run's
    `finishedAt` tells two logs apart even when the retry beat `POST /retry` here."""
    prefix = f"transfer_log:{digest(copyd_id)}"
    if header is None:
        return stream_for(db, job.offload, prefix, None)
    finished = header.get("finishedAt")
    run = finished if isinstance(finished, str) and finished else None
    identity = run or f"attempt:{copy_destinations.try_number(job)}"
    return stream_for(db, job.offload, prefix, identity)


def _apply_header(job: CopyJob, copyd_id: str, header: dict[str, Any]) -> None:
    if header.get("schema") != SCHEMA:
        raise AppError(
            422, "unknown_transfer_log", f"Expected {SCHEMA}, got {header.get('schema')}."
        )
    if header.get("mode") == "offload" and job.copyd_job_id is None:
        job.copyd_job_id = copyd_id  # the log beat the job.accepted event here
    copy_destinations.attach(job, copyd_id, list(header.get("destinations") or []))


def _finish(db: Session, run: Run) -> None:
    """Planned files the log never confirmed are missing (or failed, if the job failed)."""
    now, job = utcnow(), run.job
    for destination in run.destinations.values():
        destination.transfer_log_received_at = now
    job_ok = all(d.state is DestinationState.COMPLETED for d in run.destinations.values())
    if not job_ok:
        untouched = in_job(job) & (AssetFile.copy_status == CopyStatus.EXPECTED)
        restore_verified(db, job.offload, untouched)
        _flag_failed_destinations(db, run)
    for media in _unconfirmed(db, run, job_ok):
        _settle_unconfirmed(db, job, media, job_ok)
    recompute_assets(db, job.offload)
    copies_nothing = job.planned_file_count == 0
    if (copies_nothing or not run.is_index) and job.status in SETTLES:
        if job.status in RETRYABLE | EARLY:
            transition(job, OffloadStatus.QUEUED)  # wah-copyd reran it before POST /retry
        if job_ok:
            auto_clear(db, job, CLEARED_BY_SUCCESS)
            resolve_retried(db, job)
        settle_job(db, job)
    recompute_card(db, job.offload)


def _flag_failed_destinations(db: Session, run: Run) -> None:
    """Raised here too: the log can arrive before `job.completed`."""
    for destination in run.destinations.values():
        if destination.state is not DestinationState.COMPLETED:
            message = f"{destination.label}: the copy failed"
            spec = IssueSpec(IssueKind.TRANSFER_FAILED, Severity.ERROR, message, destination)
            raise_issue(db, run.job, spec)


def _unconfirmed(db: Session, run: Run, job_ok: bool) -> list[AssetFile]:
    """What the job should have done but its log doesn't show. After a job that failed, a file
    with copies from elsewhere keeps its status."""
    if run.is_index:
        waiting = AssetFile.copy_status == CopyStatus.PENDING_INDEX
        mine = (AssetFile.copy_job_id == run.job.id) & waiting
    elif job_ok:
        mine = none_copied(run.job) & (AssetFile.copy_status != CopyStatus.FAILED)
    else:
        mine = in_job(run.job) & (AssetFile.copy_status == CopyStatus.EXPECTED)
    return list(db.scalars(select(AssetFile).where(mine)))


def _settle_unconfirmed(db: Session, job: CopyJob, media: AssetFile, job_ok: bool) -> None:
    if not job_ok:
        media.copy_status = CopyStatus.FAILED  # the transfer_failed issue covers it
        return
    media.copy_status = CopyStatus.MISSING
    severity = Severity.WARNING if media.role is FileRole.SYSTEM else Severity.ERROR
    message = f"{media.card_relative_path} is in the manifest but wasn't copied"
    raise_issue(db, job, IssueSpec(IssueKind.MISSING_FILE, severity, message, media=media))
