"""The offload watchdog, run every minute (dev-docs/03 Flagging failures, watchdog rows)."""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.models import (
    Asset,
    AssetFile,
    Issue,
    IssueKind,
    MetadataStatus,
    Offload,
    OffloadStatus,
    PlanState,
    Severity,
)
from wah_server.services.assets import expire_reservations
from wah_server.services.issues import IssueSpec, raise_issue
from wah_server.services.offload_status import recompute_card, transition
from wah_server.services.resolve_sweeper import sweep_leases

NOT_STARTED_AFTER = timedelta(minutes=2)
METADATA_AFTER = timedelta(minutes=30)
MIN_STALL = timedelta(minutes=10)
ASSUMED_BYTES_PER_SECOND = 100_000_000
FINISHED = {OffloadStatus.COMPLETED, OffloadStatus.COMPLETED_WITH_WARNINGS, OffloadStatus.FAILED}


def run_watchdog(db: Session, now: datetime | None = None) -> dict[str, int]:
    """One pass: not started, stalled, missing clip metadata, stale path reservations,
    expired Resolve job leases."""
    now = now or utcnow()
    return {
        "not_started": _not_started(db, now),
        "stalled": _stalled(db, now),
        "metadata_failed": _metadata_missing(db, now),
        "reservations_expired": expire_reservations(db),
        "resolve_leases_expired": sweep_leases(db, now),
    }


def stall_limit(offload: Offload) -> timedelta:
    """3x the time the planned bytes should take at 100 MB/s, at least 10 minutes."""
    expected = timedelta(seconds=offload.planned_bytes / ASSUMED_BYTES_PER_SECOND)
    return max(MIN_STALL, 3 * expected)


def _not_started(db: Session, now: datetime) -> int:
    stuck = db.scalars(
        select(Offload).where(
            Offload.status == OffloadStatus.PENDING, Offload.committed_at < now - NOT_STARTED_AFTER
        )
    ).all()
    for offload in stuck:
        transition(offload, OffloadStatus.NOT_STARTED)
        message = "wah-copyd never reported the job as accepted"
        raise_issue(db, offload, IssueSpec(IssueKind.NOT_STARTED, Severity.ERROR, message))
        recompute_card(db, offload)
    return len(stuck)


def _stalled(db: Session, now: datetime) -> int:
    watched = {OffloadStatus.QUEUED, OffloadStatus.COPYING, OffloadStatus.STALLED}
    count = 0
    for offload in db.scalars(select(Offload).where(Offload.status.in_(watched))):
        quiet = now - (offload.last_event_at or offload.committed_at or now)
        limit = stall_limit(offload)
        if quiet <= limit:
            continue
        if offload.status is not OffloadStatus.STALLED:
            transition(offload, OffloadStatus.STALLED)
        severity = Severity.ERROR if quiet > 2 * limit else Severity.WARNING
        message = f"No word from wah-copyd for {int(quiet.total_seconds() // 60)} min"
        issue = raise_issue(db, offload, IssueSpec(IssueKind.STALLED, severity, message))
        issue.severity = severity  # escalates an open warning to an error
        count += 1
    return count


def _metadata_missing(db: Session, now: datetime) -> int:
    finished = db.scalars(
        select(Offload).where(
            Offload.status.in_(FINISHED), Offload.last_event_at < now - METADATA_AFTER
        )
    ).all()
    count = 0
    for offload in finished:
        if _has_pending_clips(db, offload) and not _already_flagged(db, offload):
            message = "No clip metadata arrived within 30 minutes"
            raise_issue(
                db, offload, IssueSpec(IssueKind.METADATA_FAILED, Severity.WARNING, message)
            )
            count += 1
    return count


def _has_pending_clips(db: Session, offload: Offload) -> bool:
    planned_clips = select(AssetFile.asset_id).where(
        AssetFile.offload_id == offload.id,
        AssetFile.attempt == offload.attempt,
        AssetFile.plan_state == PlanState.PLANNED,
    )
    pending = select(Asset.id).where(
        Asset.id.in_(planned_clips), Asset.metadata_status == MetadataStatus.PENDING
    )
    return db.scalar(pending.limit(1)) is not None


def _already_flagged(db: Session, offload: Offload) -> bool:
    """Once per attempt, even after someone acknowledged or resolved it."""
    return (
        db.scalar(
            select(Issue.id)
            .where(
                Issue.offload_id == offload.id,
                Issue.kind == IssueKind.METADATA_FAILED,
                Issue.detected_at >= offload.committed_at,
            )
            .limit(1)
        )
        is not None
    )
