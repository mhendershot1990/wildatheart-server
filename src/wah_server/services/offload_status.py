"""A card's status, from its files and copy jobs (dev-docs/02 lifecycles)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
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
IN_PROGRESS = {S.PENDING, S.QUEUED, S.NOT_STARTED, S.COPYING, S.SUSPENDED, S.STALLED, S.RECONCILING}


def recompute_card(db: Session, offload: Offload) -> None:
    """Secured only when no copy job is busy, no file waits for one, every planned file is
    secured, in-place files are indexed and there are no open errors."""
    db.flush()
    offload.waiting_file_count = _waiting(db, offload)
    was_secured = offload.card_status is CardStatus.SECURED
    if open_counts(db, offload)[Severity.ERROR]:
        offload.card_status = CardStatus.HAS_ISSUES
    elif offload.status in IN_PROGRESS:
        offload.card_status = CardStatus.OFFLOADING
    elif offload.committed_at and not offload.waiting_file_count and _all_files_safe(db, offload):
        offload.card_status = CardStatus.SECURED
        offload.secured_at = offload.secured_at or utcnow()
    else:
        offload.card_status = CardStatus.REGISTERED
    event_feed.card_changed(db, offload, was_secured)


def _waiting(db: Session, offload: Offload) -> int:
    waiting = select(func.count()).where(
        AssetFile.offload_id == offload.id,
        AssetFile.attempt == offload.attempt,
        AssetFile.plan_state == PlanState.WAITING,
    )
    return db.scalar(waiting) or 0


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
            (AssetFile.plan_state == PlanState.WAITING)
            | (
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
