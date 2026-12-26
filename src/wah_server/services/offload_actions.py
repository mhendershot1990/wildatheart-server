"""Cancelling and retrying an offload (dev-docs/03 Resolving issues: Retry)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    AssetFile,
    CopyStatus,
    DestinationState,
    Issue,
    Offload,
    OffloadDestination,
    OffloadStatus,
    Resolution,
)
from wah_server.services import audit, event_feed
from wah_server.services.common import get_by_uuid
from wah_server.services.copy_destinations import current_attempt
from wah_server.services.file_status import recompute_assets
from wah_server.services.offload_reopen import withdraw
from wah_server.services.offload_status import ALLOWED, recompute_card, transition
from wah_server.services.verified_copies import UNTOUCHED_OR_SKIPPED, restore_verified

RETRYABLE = {OffloadStatus.FAILED, OffloadStatus.COMPLETED_WITH_WARNINGS}


def cancel_offload(db: Session, actor: Actor, uuid: str) -> Offload:
    """Stop an offload that hasn't finished; its files stay registered."""
    offload = get_by_uuid(db, Offload, uuid)
    stop(db, offload)
    audit.record(db, actor, "offload.cancel", offload)
    return offload


def stop(db: Session, offload: Offload) -> bool:
    """End this attempt; earlier verified copies still count. True if it never copied anything
    and the offload is back to its last finished attempt."""
    if OffloadStatus.CANCELED not in ALLOWED[offload.status]:
        transition(offload, OffloadStatus.CANCELED)  # refuses, or does nothing
        return False
    withdrawn = withdraw(db, offload)
    if not withdrawn:
        transition(offload, OffloadStatus.CANCELED)
    restore_verified(db, offload, UNTOUCHED_OR_SKIPPED)
    recompute_assets(db, offload)
    recompute_card(db, offload)
    return withdrawn


def retry_offload(db: Session, actor: Actor, uuid: str, label: str | None) -> Offload:
    """A new attempt for the failed destinations (or the named one), same roots."""
    offload = get_by_uuid(db, Offload, uuid)
    if offload.status not in RETRYABLE:
        raise AppError(409, "not_retryable", f"A {offload.status.value} offload can't be retried.")
    targets = [d for d in current_attempt(offload) if _needs_retry(d, label)]
    if not targets:
        raise AppError(422, "nothing_to_retry", "No failed destination matches.")
    for old in targets:
        db.add(
            OffloadDestination(
                offload=offload,
                offload_attempt=offload.attempt,
                label=old.label,
                storage_root_id=old.storage_root_id,
                destination_path=old.destination_path,
                absolute_destination_path=old.absolute_destination_path,
                attempt=old.attempt + 1,
            )
        )
    transition(offload, OffloadStatus.QUEUED)
    db.flush()
    after = {"destinations": [d.label for d in targets], "attempt": targets[0].attempt + 1}
    audit.record(db, actor, "offload.retry", offload, audit.Change(after=after))
    recompute_card(db, offload)
    return offload


def resolve_retried(db: Session, offload: Offload) -> None:
    """After a good attempt: close issues on destinations it redid and on files now secured."""
    # Not only attempt > 1: a wah-copyd `retry` that finished before POST /retry reran the
    # destinations under their old attempt rows.
    completed = {d.label for d in current_attempt(offload) if d.state is DestinationState.COMPLETED}
    open_issues = db.scalars(
        select(Issue).where(Issue.offload_id == offload.id, Issue.resolved_at.is_(None))
    ).all()
    for issue in open_issues:
        if _fixed(db, issue, completed):
            issue.resolved_at = utcnow()
            issue.resolution = Resolution.RETRIED
            event_feed.issue_changed(db, issue)


def _fixed(db: Session, issue: Issue, redone_labels: set[str]) -> bool:
    if issue.asset_file_id is not None:
        media = db.get_one(AssetFile, issue.asset_file_id)
        return media.copy_status is CopyStatus.SECURED
    if issue.offload_destination_id is not None:
        destination = db.get_one(OffloadDestination, issue.offload_destination_id)
        return destination.label in redone_labels
    return False


def _needs_retry(destination: OffloadDestination, label: str | None) -> bool:
    if label is not None:
        return destination.label == label
    return destination.state is not DestinationState.COMPLETED
