"""The offload watchdog, run every minute (dev-docs/03 Flagging failures, watchdog rows)."""

from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.models import (
    Asset,
    AssetFile,
    CopyJob,
    Issue,
    IssueKind,
    MetadataStatus,
    Offload,
    OffloadStatus,
    PlanState,
    ResolvePart,
    Severity,
)
from wah_server.services.assets import expire_reservations
from wah_server.services.copy_job_resolve import send_part
from wah_server.services.copy_job_status import transition
from wah_server.services.issues import IssueSpec, raise_issue
from wah_server.services.job_files import in_job
from wah_server.services.offload_status import recompute_card
from wah_server.services.resolve_sweeper import sweep_leases

NOT_STARTED_AFTER = timedelta(minutes=2)
METADATA_AFTER = timedelta(minutes=30)
MIN_STALL = timedelta(minutes=10)
ASSUMED_BYTES_PER_SECOND = 100_000_000
COPIED = {OffloadStatus.COMPLETED, OffloadStatus.COMPLETED_WITH_WARNINGS}
FINISHED = COPIED | {OffloadStatus.FAILED}

BUSY = {
    OffloadStatus.COPYING,
    OffloadStatus.SUSPENDED,
    OffloadStatus.STALLED,
    OffloadStatus.RECONCILING,
}


def run_watchdog(db: Session, now: datetime | None = None) -> dict[str, int]:
    """One pass: not started, stalled, missing clip metadata, stale path reservations,
    expired Resolve job leases, and the Resolve part of copies that are done."""
    now = now or utcnow()
    return {
        "not_started": _not_started(db, now),
        "stalled": _stalled(db, now),
        "metadata_failed": _metadata_missing(db, now),
        "reservations_expired": expire_reservations(db),
        "resolve_leases_expired": sweep_leases(db, now),
        "resolve_parts_done": _send_parts(db, now),
    }


def stall_limit(job: CopyJob) -> timedelta:
    """3x the time the planned bytes should take at 100 MB/s, at least 10 minutes."""
    expected = timedelta(seconds=job.planned_bytes / ASSUMED_BYTES_PER_SECOND)
    return max(MIN_STALL, 3 * expected)


def _current_jobs(db: Session, statuses: set[OffloadStatus]) -> list[CopyJob]:
    """Jobs in these states, except those of earlier attempts."""
    stmt = select(CopyJob).join(Offload).where(CopyJob.attempt == Offload.attempt)
    return list(db.scalars(stmt.where(CopyJob.status.in_(statuses)).order_by(CopyJob.id)))


def _not_started(db: Session, now: datetime) -> int:
    pending = _current_jobs(db, {OffloadStatus.PENDING})
    stuck = [job for job in pending if (job.committed_at or now) < now - NOT_STARTED_AFTER]
    for job in stuck:
        transition(job, OffloadStatus.NOT_STARTED)
        message = "wah-copyd never reported the job as accepted"
        raise_issue(db, job, IssueSpec(IssueKind.NOT_STARTED, Severity.ERROR, message))
        recompute_card(db, job.offload)
    return len(stuck)


def _stalled(db: Session, now: datetime) -> int:
    count = 0
    watched = {OffloadStatus.QUEUED, OffloadStatus.COPYING, OffloadStatus.STALLED}
    for job in _current_jobs(db, watched):
        quiet = now - _last_word(db, job, now)
        limit = stall_limit(job)
        if quiet <= limit:
            continue
        if job.status is not OffloadStatus.STALLED:
            transition(job, OffloadStatus.STALLED)
        severity = Severity.ERROR if quiet > 2 * limit else Severity.WARNING
        message = f"No word from wah-copyd for {int(quiet.total_seconds() // 60)} min"
        issue = raise_issue(db, job, IssueSpec(IssueKind.STALLED, severity, message))
        issue.severity = severity  # escalates an open warning to an error
        count += 1
    return count


def _last_word(db: Session, job: CopyJob, now: datetime) -> datetime:
    """When wah-copyd last said something about it. It runs one job at a time, so a queued
    job waits its turn while another one on its workstation is busy, or just was."""
    heard = job.last_event_at or job.committed_at or now
    if job.status is not OffloadStatus.QUEUED:
        return heard
    on_station = Offload.workstation_id == job.offload.workstation_id
    if any(db.scalars(select(CopyJob.id).join(Offload).where(on_station, _is_busy()).limit(1))):
        return now
    last = db.scalar(select(func.max(CopyJob.last_event_at)).join(Offload).where(on_station))
    return max(heard, last or heard)


def _is_busy() -> ColumnElement[bool]:
    return CopyJob.status.in_(BUSY) & (CopyJob.attempt == Offload.attempt)


def _metadata_missing(db: Session, now: datetime) -> int:
    count = 0
    for job in _current_jobs(db, FINISHED):
        if job.last_event_at is None or job.last_event_at >= now - METADATA_AFTER:
            continue
        if _has_pending_clips(db, job) and not _already_flagged(db, job):
            message = "No clip metadata arrived within 30 minutes"
            raise_issue(db, job, IssueSpec(IssueKind.METADATA_FAILED, Severity.WARNING, message))
            count += 1
    return count


def _send_parts(db: Session, now: datetime) -> int:
    """Send what waited for its copy, once the clips' timecode is in or is overdue."""
    waiting = [j for j in _current_jobs(db, COPIED) if j.resolve_part is ResolvePart.WAITING]
    ready = [
        job
        for job in waiting
        if (job.last_event_at or now) < now - METADATA_AFTER or not _has_pending_clips(db, job)
    ]
    for job in ready:
        send_part(db, job)
    return len(ready)


def _has_pending_clips(db: Session, job: CopyJob) -> bool:
    planned_clips = select(AssetFile.asset_id).where(
        in_job(job), AssetFile.plan_state == PlanState.PLANNED
    )
    pending = select(Asset.id).where(
        Asset.id.in_(planned_clips), Asset.metadata_status == MetadataStatus.PENDING
    )
    return db.scalar(pending.limit(1)) is not None


def _already_flagged(db: Session, job: CopyJob) -> bool:
    """Once per job, even after someone acknowledged or resolved it."""
    flagged = select(Issue.id).where(
        Issue.copy_job_id == job.id, Issue.kind == IssueKind.METADATA_FAILED
    )
    return db.scalar(flagged.limit(1)) is not None
