"""Raising and auto-clearing offload issues (dev-docs/03 Flagging failures)."""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.models import (
    AssetFile,
    CopyJob,
    Issue,
    IssueKind,
    Offload,
    OffloadDestination,
    Resolution,
    Severity,
)
from wah_server.services import event_feed


@dataclass(frozen=True)
class IssueSpec:
    kind: IssueKind
    severity: Severity
    message: str
    destination: OffloadDestination | None = None
    media: AssetFile | None = None
    details: dict[str, Any] = field(default_factory=dict)


def raise_issue(db: Session, job: CopyJob, spec: IssueSpec) -> Issue:
    """Open an issue, unless the same one (kind, destination, file) is already open."""
    destination_id = spec.destination.id if spec.destination else None
    media_id = spec.media.id if spec.media else None
    existing = db.scalar(
        select(Issue).where(
            Issue.copy_job_id == job.id,
            Issue.kind == spec.kind,
            Issue.offload_destination_id.is_(destination_id)
            if destination_id is None
            else Issue.offload_destination_id == destination_id,
            Issue.asset_file_id.is_(media_id)
            if media_id is None
            else Issue.asset_file_id == media_id,
            Issue.resolved_at.is_(None),
        )
    )
    if existing is not None:
        return existing
    issue = Issue(
        offload_id=job.offload_id,
        copy_job_id=job.id,
        offload_destination_id=destination_id,
        asset_file_id=media_id,
        asset_id=spec.media.asset_id if spec.media else None,
        kind=spec.kind,
        severity=spec.severity,
        message=spec.message[:1000],
        details_json=spec.details or None,
        detected_at=utcnow(),
    )
    db.add(issue)
    db.flush()
    event_feed.issue_changed(db, issue)
    return issue


def auto_clear(db: Session, owner: CopyJob | Offload, kinds: set[IssueKind]) -> int:
    """Resolve open issues of these kinds as `auto_cleared` (the missing signal arrived)."""
    open_issues = db.scalars(select(Issue).where(_open_on(owner), Issue.kind.in_(kinds))).all()
    for issue in open_issues:
        issue.resolved_at = utcnow()
        issue.resolution = Resolution.AUTO_CLEARED
        event_feed.issue_changed(db, issue)
    return len(open_issues)


def open_counts(db: Session, owner: CopyJob | Offload) -> dict[Severity, int]:
    """Open issues on a copy job, or on every job an offload ever had, by severity."""
    counts = dict.fromkeys(Severity, 0)
    rows = db.scalars(select(Issue.severity).where(_open_on(owner)))
    for severity in rows:
        counts[severity] += 1
    return counts


def _open_on(owner: CopyJob | Offload) -> ColumnElement[bool]:
    column = Issue.copy_job_id if isinstance(owner, CopyJob) else Issue.offload_id
    return (column == owner.id) & Issue.resolved_at.is_(None)
