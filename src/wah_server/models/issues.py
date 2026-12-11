"""Offload issues and the raw wah-copyd event store (dev-docs/02)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import IssueKind, Resolution, Severity


class OffloadIssue(IdMixin, PublicIdMixin, TimestampMixin, Base):
    __tablename__ = "offload_issues"
    __table_args__ = (
        Index("ix_offload_issues_offload_open", "offload_id", "resolved_at"),
        # The same open problem is never raised twice (NULLs compared as 0).
        Index(
            "uq_offload_issues_open",
            "offload_id",
            "kind",
            func.coalesce(text("offload_destination_id"), 0),
            func.coalesce(text("media_file_id"), 0),
            unique=True,
            sqlite_where=text("resolved_at IS NULL"),
        ),
    )

    offload_id: Mapped[int] = mapped_column(ForeignKey("offloads.id", ondelete="RESTRICT"))
    offload_destination_id: Mapped[int | None] = mapped_column(
        ForeignKey("offload_destinations.id", ondelete="RESTRICT")
    )
    media_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("media_files.id", ondelete="RESTRICT")
    )
    clip_id: Mapped[int | None] = mapped_column(ForeignKey("clips.id", ondelete="RESTRICT"))
    kind: Mapped[IssueKind] = mapped_column(str_enum(IssueKind))
    severity: Mapped[Severity] = mapped_column(str_enum(Severity))
    message: Mapped[str] = mapped_column(String(1000))
    details_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    detected_at: Mapped[datetime]
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    acknowledged_at: Mapped[datetime | None]
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    resolved_at: Mapped[datetime | None]
    resolution: Mapped[Resolution | None] = mapped_column(str_enum(Resolution))
    resolution_note: Mapped[str | None] = mapped_column(String(2000))


class TransferEvent(IdMixin, Base):
    """Every spooled wah-copyd event, stored before it is processed (replayable)."""

    __tablename__ = "transfer_events"
    __table_args__ = (Index("ix_transfer_events_unprocessed", "processed_at"),)

    spool_id: Mapped[str] = mapped_column(String(64), unique=True)
    event_type: Mapped[str] = mapped_column(String(32))
    occurred_at: Mapped[datetime]
    received_at: Mapped[datetime]
    workstation_id: Mapped[int | None] = mapped_column(
        ForeignKey("workstations.id", ondelete="RESTRICT")
    )
    copyd_version: Mapped[str | None] = mapped_column(String(64))
    copy_job_id: Mapped[str | None] = mapped_column(String(64), index=True)
    offload_id: Mapped[int | None] = mapped_column(ForeignKey("offloads.id", ondelete="RESTRICT"))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    processed_at: Mapped[datetime | None]
    process_error: Mapped[str | None] = mapped_column(String(1000))
