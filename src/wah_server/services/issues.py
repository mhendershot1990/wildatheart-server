"""Raising and auto-clearing offload issues (dev-docs/03 Flagging failures)."""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.models import (
    IssueKind,
    MediaFile,
    Offload,
    OffloadDestination,
    OffloadIssue,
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
    media: MediaFile | None = None
    details: dict[str, Any] = field(default_factory=dict)


def raise_issue(db: Session, offload: Offload, spec: IssueSpec) -> OffloadIssue:
    """Open an issue, unless the same one (kind, destination, file) is already open."""
    destination_id = spec.destination.id if spec.destination else None
    media_id = spec.media.id if spec.media else None
    existing = db.scalar(
        select(OffloadIssue).where(
            OffloadIssue.offload_id == offload.id,
            OffloadIssue.kind == spec.kind,
            OffloadIssue.offload_destination_id.is_(destination_id)
            if destination_id is None
            else OffloadIssue.offload_destination_id == destination_id,
            OffloadIssue.media_file_id.is_(media_id)
            if media_id is None
            else OffloadIssue.media_file_id == media_id,
            OffloadIssue.resolved_at.is_(None),
        )
    )
    if existing is not None:
        return existing
    issue = OffloadIssue(
        offload_id=offload.id,
        offload_destination_id=destination_id,
        media_file_id=media_id,
        clip_id=spec.media.clip_id if spec.media else None,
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


def auto_clear(db: Session, offload: Offload, kinds: set[IssueKind]) -> int:
    """Resolve open issues of these kinds as `auto_cleared` (the missing signal arrived)."""
    open_issues = db.scalars(
        select(OffloadIssue).where(
            OffloadIssue.offload_id == offload.id,
            OffloadIssue.kind.in_(kinds),
            OffloadIssue.resolved_at.is_(None),
        )
    ).all()
    for issue in open_issues:
        issue.resolved_at = utcnow()
        issue.resolution = Resolution.AUTO_CLEARED
        event_feed.issue_changed(db, issue)
    return len(open_issues)


def open_counts(db: Session, offload: Offload) -> dict[Severity, int]:
    """Open issues on an offload, by severity."""
    counts = dict.fromkeys(Severity, 0)
    rows = db.scalars(
        select(OffloadIssue.severity).where(
            OffloadIssue.offload_id == offload.id, OffloadIssue.resolved_at.is_(None)
        )
    )
    for severity in rows:
        counts[severity] += 1
    return counts
