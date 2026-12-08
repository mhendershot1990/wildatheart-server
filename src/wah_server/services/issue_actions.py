"""People acting on offload issues: acknowledge, accept, ignore (dev-docs/03 Resolving issues)."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import Offload, OffloadIssue, OffloadStatus, Project, Resolution, Severity
from wah_server.services import audit
from wah_server.services.common import PageRequest, get_by_uuid, paginate
from wah_server.services.issues import open_counts
from wah_server.services.offload_status import recompute_roll, transition

AUDITED_FIELDS = [
    "kind",
    "severity",
    "acknowledged_at",
    "resolved_at",
    "resolution",
    "resolution_note",
]
SETTLED_BY_PEOPLE = {OffloadStatus.FAILED, OffloadStatus.COMPLETED_WITH_WARNINGS}


@dataclass(frozen=True)
class IssueFilters:
    project_uuid: str | None = None
    offload_uuid: str | None = None
    severity: Severity | None = None
    open_only: bool = False


def list_issues(
    db: Session, filters: IssueFilters, page: PageRequest
) -> tuple[list[OffloadIssue], str | None]:
    """Issues newest first, by project, offload, severity and/or open."""
    stmt = select(OffloadIssue)
    if filters.offload_uuid is not None:
        offload = get_by_uuid(db, Offload, filters.offload_uuid)
        stmt = stmt.where(OffloadIssue.offload_id == offload.id)
    if filters.project_uuid is not None:
        project = get_by_uuid(db, Project, filters.project_uuid)
        stmt = stmt.where(
            OffloadIssue.offload_id.in_(select(Offload.id).where(Offload.project_id == project.id))
        )
    if filters.severity is not None:
        stmt = stmt.where(OffloadIssue.severity == filters.severity)
    if filters.open_only:
        stmt = stmt.where(OffloadIssue.resolved_at.is_(None))
    return paginate(db, stmt, OffloadIssue, page)


def acknowledge(db: Session, actor: Actor, uuid: str) -> OffloadIssue:
    """ "I've seen it": the issue stays open but stops repeat notifications."""
    issue = get_by_uuid(db, OffloadIssue, uuid)
    if issue.acknowledged_at is None:
        before = audit.snapshot(issue, AUDITED_FIELDS)
        issue.acknowledged_by = actor.user_id
        issue.acknowledged_at = utcnow()
        db.flush()
        change = audit.diff(before, audit.snapshot(issue, AUDITED_FIELDS))
        audit.record(db, actor, "offload.issue.acknowledge", issue, change)
    return issue


def resolve(
    db: Session, actor: Actor, uuid: str, resolution: Resolution, note: str
) -> OffloadIssue:
    """Accept (can't be fixed) or ignore (false positive); the offload and roll re-settle."""
    issue = get_by_uuid(db, OffloadIssue, uuid)
    if issue.resolved_at is not None:
        raise AppError(409, "issue_resolved", "This issue is already resolved.")
    before = audit.snapshot(issue, AUDITED_FIELDS)
    issue.resolved_by = actor.user_id
    issue.resolved_at = utcnow()
    issue.resolution = resolution
    issue.resolution_note = note
    db.flush()
    change = audit.diff(before, audit.snapshot(issue, AUDITED_FIELDS))
    audit.record(db, actor, f"offload.issue.{resolution.value}", issue, change)
    offload = db.get_one(Offload, issue.offload_id)
    resettle(db, offload)
    return issue


def resettle(db: Session, offload: Offload) -> None:
    """A failed offload whose errors are all resolved completes (with warnings if any open)."""
    if offload.status in SETTLED_BY_PEOPLE:
        counts = open_counts(db, offload)
        if not counts[Severity.ERROR]:
            target = (
                OffloadStatus.COMPLETED_WITH_WARNINGS
                if counts[Severity.WARNING]
                else OffloadStatus.COMPLETED
            )
            transition(offload, target)
    recompute_roll(db, offload.roll)
