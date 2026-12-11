"""Offload and roll status: the transition table and recompute (dev-docs/02 lifecycles)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    CopyStatus,
    FileRole,
    MediaFile,
    Offload,
    OffloadIssue,
    OffloadStatus,
    PlanState,
    Resolution,
    Roll,
    RollStatus,
    Severity,
)
from wah_server.services import event_feed
from wah_server.services.issues import open_counts

S = OffloadStatus
RUNNING = {S.QUEUED, S.COPYING, S.SUSPENDED, S.STALLED}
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
IN_PROGRESS = {S.PENDING, S.QUEUED, S.NOT_STARTED, S.COPYING, S.SUSPENDED, S.STALLED, S.RECONCILING}


def transition(offload: Offload, to: OffloadStatus) -> bool:
    """Move an offload along its lifecycle; same state is a no-op, anything else illegal is 409."""
    if offload.status is to:
        return False
    if to not in ALLOWED[offload.status]:
        raise AppError(
            409,
            "illegal_transition",
            f"An offload can't go from {offload.status.value} to {to.value}.",
        )
    offload.status = to
    if to is S.COPYING and offload.started_at is None:
        offload.started_at = utcnow()
    if to in {S.COMPLETED, S.CANCELED}:
        offload.completed_at = utcnow()
    event_feed.offload_changed(offload)
    return True


def settle_offload(db: Session, offload: Offload) -> None:
    """After reconcile: completed, completed with warnings, or failed — by open issues."""
    counts = open_counts(db, offload)
    if offload.status is not S.RECONCILING:
        transition(offload, S.RECONCILING)
    if counts[Severity.ERROR]:
        transition(offload, S.FAILED)
    elif counts[Severity.WARNING]:
        transition(offload, S.COMPLETED_WITH_WARNINGS)
    else:
        transition(offload, S.COMPLETED)


def recompute_roll(db: Session, roll: Roll) -> None:
    """Secured only when every planned file is secured, in-place files indexed, no open errors."""
    offloads = db.scalars(select(Offload).where(Offload.roll_id == roll.id)).all()
    open_errors = db.scalar(
        select(OffloadIssue.id)
        .where(
            OffloadIssue.offload_id.in_([o.id for o in offloads]),
            OffloadIssue.severity == Severity.ERROR,
            OffloadIssue.resolved_at.is_(None),
        )
        .limit(1)
    )
    was_secured = roll.status is RollStatus.SECURED
    if open_errors is not None:
        roll.status = RollStatus.HAS_ISSUES
    elif any(o.status in IN_PROGRESS for o in offloads):
        roll.status = RollStatus.OFFLOADING
    elif offloads and _all_files_safe(db, roll):
        roll.status = RollStatus.SECURED
        roll.secured_at = roll.secured_at or utcnow()
    else:
        roll.status = RollStatus.REGISTERED
    event_feed.roll_changed(db, roll, was_secured)


def _all_files_safe(db: Session, roll: Roll) -> bool:
    # A failure a producer accepted ("corrupted in camera") no longer blocks the roll.
    accepted = select(OffloadIssue.media_file_id).where(
        OffloadIssue.resolution == Resolution.ACCEPTED, OffloadIssue.media_file_id.is_not(None)
    )
    unsafe = db.scalar(
        select(MediaFile.id)
        .where(
            MediaFile.roll_id == roll.id,
            MediaFile.role != FileRole.SYSTEM,
            MediaFile.id.not_in(accepted),
            (
                (MediaFile.plan_state == PlanState.PLANNED)
                & (MediaFile.copy_status != CopyStatus.SECURED)
            )
            | (
                (MediaFile.plan_state == PlanState.IN_PLACE)
                & (MediaFile.copy_status != CopyStatus.INDEXED)
            ),
        )
        .limit(1)
    )
    return unsafe is None
