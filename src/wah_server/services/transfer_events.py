"""Ingesting spooled wah-copyd events: store raw first, then process (dev-docs/03 rules 6-7)."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import CopyJob, InboxItem, InboxKind, IssueKind, OffloadStatus, Severity
from wah_server.schemas.transfers import IngestResult, TransferEventIn
from wah_server.services.copy_destinations import newest_tries
from wah_server.services.issues import IssueSpec, auto_clear, raise_issue
from wah_server.services.transfer_handlers import HANDLERS

LATE_AFTER = timedelta(minutes=10)
PROGRESS = {"job.accepted", "job.state", "volume.removed"}
IS_EVENT = InboxItem.kind == InboxKind.EVENT


class UnmatchedEventError(LookupError):
    """The event names no copy job this server knows (e.g. wah-copyd used by hand)."""


def ingest(db: Session, principal: Principal, event: TransferEventIn) -> IngestResult:
    """`duplicate` if seen before; else stored, then `processed` or `stored_unmatched`."""
    if db.scalar(select(InboxItem.id).where(InboxItem.spool_id == event.spool_id)):
        return "duplicate"
    row = InboxItem(
        kind=InboxKind.EVENT,
        spool_id=event.spool_id,
        event_type=event.type,
        occurred_at=event.occurred_at,
        received_at=utcnow(),
        workstation_id=principal.actor.workstation_id,
        copyd_version=(event.source or "").removeprefix("wah-copyd/") or None,
        copyd_job_id=_text(event.payload.get("jobId")),
        payload_json=event.payload,
    )
    db.add(row)
    db.flush()
    return process(db, row)


def process(db: Session, row: InboxItem) -> IngestResult:
    """Apply a stored event; a failure is recorded on the row (replayable), never raised."""
    try:
        with db.begin_nested():
            job = _job_for(db, row)
            _apply(db, job, row)
    except (AppError, UnmatchedEventError, KeyError, ValueError) as error:
        row.process_error = _describe(error)
        return "stored_unmatched"
    row.offload_id = job.offload_id
    row.processed_at = utcnow()
    row.process_error = None
    return "processed"


def _apply(db: Session, job: CopyJob, row: InboxItem) -> None:
    handler = HANDLERS[row.event_type or ""]
    if not job.is_current or job.status is OffloadStatus.CANCELED:
        return
    if row.copyd_version:
        job.copyd_version = row.copyd_version
    if not _is_old_news(job, row):
        handler(db, job, row.payload_json or {})
    job.last_event_at = row.received_at
    auto_clear(db, job, {IssueKind.STALLED})  # word from wah-copyd again
    _flag_if_late(db, job, row)


def list_events(db: Session, *, unprocessed: bool) -> list[InboxItem]:
    """The newest 200 stored events, optionally only those that failed to process."""
    stmt = select(InboxItem).where(IS_EVENT).order_by(InboxItem.id.desc()).limit(200)
    if unprocessed:
        stmt = stmt.where(InboxItem.processed_at.is_(None))
    return list(db.scalars(stmt))


def replay(db: Session, spool_id: str) -> IngestResult:
    """Process a stored event again (after a fix, or once its copy job exists)."""
    row = db.scalar(select(InboxItem).where(InboxItem.spool_id == spool_id))
    if row is None:
        raise AppError(404, "not_found", "No stored event with that spool id.")
    if row.processed_at is not None:
        raise AppError(409, "already_processed", "This event was processed already.")
    return process(db, row)


def _job_for(db: Session, row: InboxItem) -> CopyJob:
    ref = _text((row.payload_json or {}).get("externalRef"))
    job = db.scalar(select(CopyJob).where(CopyJob.uuid == ref)) if ref else None
    if job is None:
        raise UnmatchedEventError("no_matching_copy_job")
    return job


def _is_old_news(job: CopyJob, row: InboxItem) -> bool:
    """The run it is about already ended here: its transfer log arrived first."""
    logs = [d.transfer_log_received_at for d in newest_tries(job)]
    if row.event_type not in PROGRESS or row.occurred_at is None or not logs or None in logs:
        return False
    return row.occurred_at < min(log for log in logs if log is not None)


def _flag_if_late(db: Session, job: CopyJob, row: InboxItem) -> None:
    delay = row.received_at - (row.occurred_at or row.received_at)
    if delay > LATE_AFTER:
        message = f"{row.event_type} arrived {int(delay.total_seconds() // 60)} min late"
        raise_issue(db, job, IssueSpec(IssueKind.EVENT_SPOOLED_LATE, Severity.WARNING, message))


def _describe(error: Exception) -> str:
    if isinstance(error, AppError):
        return f"{error.code}: {error.message}"[:1000]
    return str(error)[:1000] or type(error).__name__


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None
