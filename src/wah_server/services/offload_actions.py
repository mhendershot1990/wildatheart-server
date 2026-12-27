"""Cancelling and retrying copy jobs (dev-docs/03 Resolving issues: Retry)."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    AssetFile,
    CopyJob,
    CopyStatus,
    DestinationState,
    Issue,
    IssueKind,
    Offload,
    OffloadDestination,
    OffloadStatus,
    PlanState,
    Resolution,
    VerifyMode,
)
from wah_server.services import audit, event_feed
from wah_server.services.common import get_by_uuid
from wah_server.services.copy_destinations import newest_tries
from wah_server.services.copy_job_status import ALLOWED, RETRYABLE, transition
from wah_server.services.file_status import recompute_assets
from wah_server.services.issues import auto_clear
from wah_server.services.job_files import forget_planned, in_job, move_copies
from wah_server.services.offload_reopen import withdraw
from wah_server.services.offload_status import recompute_card
from wah_server.services.verified_copies import restore_verified

# About a run that is over: they would block the card for good.
ENDED = {
    IssueKind.NOT_STARTED,
    IssueKind.STALLED,
    IssueKind.TRANSFER_FAILED,
    IssueKind.VOLUME_REMOVED,
}


def cancel_offload(db: Session, actor: Actor, uuid: str) -> Offload:
    """Stop every copy job that hasn't finished; the files stay registered."""
    offload = get_by_uuid(db, Offload, uuid)
    unfinished = [job for job in offload.jobs if OffloadStatus.CANCELED in ALLOWED[job.status]]
    if not unfinished and offload.status is not OffloadStatus.CANCELED:
        raise AppError(
            409, "illegal_transition", f"A {offload.status.value} offload can't be canceled."
        )
    stop(db, offload, unfinished)
    audit.record(db, actor, "offload.cancel", offload)
    return offload


def cancel_job(db: Session, actor: Actor, uuid: str) -> CopyJob:
    """Stop one copy job; what it didn't copy waits for another job."""
    job = current_job(db, uuid)
    stop(db, job.offload, [job])
    audit.record(db, actor, "copy_job.cancel", job)
    return job


def stop(db: Session, offload: Offload, jobs: list[CopyJob]) -> bool:
    """End these jobs; earlier verified copies still count. True if the whole attempt never
    copied anything and the offload is back to its last finished one."""
    stopped = [job for job in jobs if transition(job, OffloadStatus.CANCELED)]
    if not stopped:
        return False
    db.flush()
    withdrawn = offload.status is OffloadStatus.CANCELED and withdraw(db, offload)
    for job in stopped:
        job.resolve_part = None
        auto_clear(db, job, ENDED)
        if not withdrawn:
            _release_files(db, job)
    recompute_assets(db, offload)
    recompute_card(db, offload)
    return withdrawn


def _release_files(db: Session, job: CopyJob) -> None:
    """What only it would still copy is as safe as earlier copies made it, or waits for another
    job."""
    done = {CopyStatus.SECURED, CopyStatus.INDEXED}
    if job.verify_mode is VerifyMode.NONE:
        done.add(CopyStatus.COPIED)
    left = in_job(job) & AssetFile.copy_status.not_in(done)
    for other in job.offload.jobs:
        if other.status is not OffloadStatus.CANCELED:
            left &= ~in_job(other)
    restore_verified(db, job.offload, left, secured_only=True)
    db.execute(
        update(AssetFile)
        .where(left)
        .values(
            plan_state=PlanState.WAITING,
            copy_status=CopyStatus.WAITING,
            copy_job_id=None,
        )
        .execution_options(synchronize_session=False)
    )
    forget_planned(db, job)


def retry_job(db: Session, actor: Actor, uuid: str, label: str | None) -> CopyJob:
    """Another try for the failed destinations (or the named one), same roots."""
    job = current_job(db, uuid)
    if job.status not in RETRYABLE:
        raise AppError(409, "not_retryable", f"A {job.status.value} copy job can't be retried.")
    targets = [d for d in newest_tries(job) if _needs_retry(d, label)]
    if not targets:
        raise AppError(422, "nothing_to_retry", "No failed destination matches.")
    for old in targets:
        again = OffloadDestination(
            label=old.label,
            storage_root_id=old.storage_root_id,
            destination_path=old.destination_path,
            absolute_destination_path=old.absolute_destination_path,
            path_template_id=old.path_template_id,
            attempt=old.attempt + 1,
        )
        job.destinations.append(again)
        db.flush()
        move_copies(db, old, again)
    transition(job, OffloadStatus.QUEUED)
    db.flush()
    after = {"destinations": [d.label for d in targets], "attempt": targets[0].attempt + 1}
    audit.record(db, actor, "copy_job.retry", job, audit.Change(after=after))
    recompute_card(db, job.offload)
    return job


def current_job(db: Session, uuid: str) -> CopyJob:
    """A copy job of its offload's current attempt."""
    job = get_by_uuid(db, CopyJob, uuid)
    if not job.is_current:
        raise AppError(409, "old_copy_job", "This card was offloaded again since.")
    return job


def resolve_retried(db: Session, job: CopyJob) -> None:
    """After a good try: close issues on destinations it redid and on files now secured."""
    completed = {d.label for d in newest_tries(job) if d.state is DestinationState.COMPLETED}
    open_issues = db.scalars(
        select(Issue).where(Issue.offload_id == job.offload_id, Issue.resolved_at.is_(None))
    ).all()
    for issue in open_issues:
        if _fixed(db, job, issue, completed):
            issue.resolved_at = utcnow()
            issue.resolution = Resolution.RETRIED
            event_feed.issue_changed(db, issue)


def _fixed(db: Session, job: CopyJob, issue: Issue, redone_labels: set[str]) -> bool:
    if issue.asset_file_id is not None:
        media = db.get_one(AssetFile, issue.asset_file_id)
        its_own = (AssetFile.id == media.id) & in_job(job)
        if job.verify_mode is VerifyMode.NONE and db.scalar(select(AssetFile.id).where(its_own)):
            return media.copy_status is CopyStatus.COPIED  # all it can be without a check
        return media.copy_status is CopyStatus.SECURED
    if issue.offload_destination_id is not None:
        destination = db.get_one(OffloadDestination, issue.offload_destination_id)
        another = destination.job.is_current and destination.job is not job
        return destination.label in redone_labels and not another
    return False


def _needs_retry(destination: OffloadDestination, label: str | None) -> bool:
    if label is not None:
        return destination.label == label
    return destination.state is not DestinationState.COMPLETED
