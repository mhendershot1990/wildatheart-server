"""Offload and card status: the transition table and recompute (dev-docs/02 lifecycles)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    AssetFile,
    CardStatus,
    CopyStatus,
    FileRole,
    Issue,
    Offload,
    OffloadStatus,
    PlanState,
    Resolution,
    Severity,
)
from wah_server.services import event_feed
from wah_server.services.issues import open_counts

S = OffloadStatus
RUNNING = {S.QUEUED, S.COPYING, S.SUSPENDED, S.STALLED}
# Back to registering: the card is offloaded again (services/offload_reopen.py).
ALLOWED: dict[OffloadStatus, set[OffloadStatus]] = {
    S.REGISTERING: {S.PENDING, S.CANCELED},
    S.PENDING: {S.QUEUED, S.NOT_STARTED, S.CANCELED, S.REGISTERING},
    S.NOT_STARTED: {S.QUEUED, S.CANCELED, S.REGISTERING},
    S.QUEUED: {S.COPYING, S.SUSPENDED, S.STALLED, S.RECONCILING, S.CANCELED},
    S.COPYING: {S.SUSPENDED, S.STALLED, S.RECONCILING, S.CANCELED},
    S.SUSPENDED: {S.COPYING, S.RECONCILING, S.CANCELED},
    S.STALLED: {S.COPYING, S.RECONCILING, S.CANCELED, S.REGISTERING},
    S.RECONCILING: {S.COMPLETED, S.COMPLETED_WITH_WARNINGS, S.FAILED},
    S.FAILED: {S.COPYING, S.QUEUED, S.COMPLETED, S.COMPLETED_WITH_WARNINGS, S.REGISTERING},
    S.COMPLETED_WITH_WARNINGS: {S.COPYING, S.QUEUED, S.COMPLETED, S.REGISTERING},
    S.COMPLETED: {S.REGISTERING},
    S.CANCELED: {S.REGISTERING},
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


def recompute_card(db: Session, offload: Offload) -> None:
    """Secured only when every planned file is secured, in-place files indexed, no open errors."""
    db.flush()
    was_secured = offload.card_status is CardStatus.SECURED
    if open_counts(db, offload)[Severity.ERROR]:
        offload.card_status = CardStatus.HAS_ISSUES
    elif offload.status in IN_PROGRESS:
        offload.card_status = CardStatus.OFFLOADING
    elif offload.committed_at is not None and _all_files_safe(db, offload):
        offload.card_status = CardStatus.SECURED
        offload.secured_at = offload.secured_at or utcnow()
    else:
        offload.card_status = CardStatus.REGISTERED
    event_feed.card_changed(db, offload, was_secured)


def _all_files_safe(db: Session, offload: Offload) -> bool:
    """Every file ever registered from the card, whichever attempt listed it."""
    # A failure a producer accepted ("corrupted in camera") no longer blocks the card.
    accepted = select(Issue.asset_file_id).where(
        Issue.resolution == Resolution.ACCEPTED, Issue.asset_file_id.is_not(None)
    )
    of_card = (AssetFile.offload_id == offload.id) & AssetFile.source_file_id.is_(None)
    unsafe = db.scalar(
        select(AssetFile.id)
        .where(
            of_card,
            AssetFile.role != FileRole.SYSTEM,
            AssetFile.id.not_in(accepted),
            (
                (AssetFile.plan_state == PlanState.PLANNED)
                & (AssetFile.copy_status != CopyStatus.SECURED)
            )
            | (
                (AssetFile.plan_state == PlanState.IN_PLACE)
                & (AssetFile.copy_status != CopyStatus.INDEXED)
            ),
        )
        .limit(1)
    )
    return unsafe is None
