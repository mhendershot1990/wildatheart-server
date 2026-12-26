"""Everything received from outside, before it is acted on (dev-docs/02 inbox)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from wah_server.db.base import Base, IdMixin
from wah_server.db.types import str_enum, utcnow
from wah_server.models.enums import InboxKind


class InboxItem(IdMixin, Base):
    """One received page (manifest, transfer log, clip metadata) or one wah-copyd event."""

    __tablename__ = "inbox"
    __table_args__ = (
        UniqueConstraint("offload_id", "stream", "page", name="uq_inbox_stream_page"),
        CheckConstraint(
            "(kind = 'event') = (spool_id IS NOT NULL) AND (kind = 'event') = (stream IS NULL)",
            name="event_or_page",
        ),
        Index("ix_inbox_unprocessed", "kind", "processed_at"),
    )

    kind: Mapped[InboxKind] = mapped_column(str_enum(InboxKind))
    received_at: Mapped[datetime] = mapped_column(default=utcnow)
    # Null for an event that names no offload we know.
    offload_id: Mapped[int | None] = mapped_column(ForeignKey("offloads.id", ondelete="RESTRICT"))
    # A manifest page's lines or an event's payload. Log and metadata pages are applied as
    # they arrive, so only their arrival is kept.
    payload_json: Mapped[Any | None] = mapped_column(JSON(none_as_null=True))

    # A page: which upload it belongs to, so a resent page is recognised.
    stream: Mapped[str | None] = mapped_column(String(80))
    page: Mapped[int | None]

    # An event, stored before it is processed so it can be replayed.
    spool_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    event_type: Mapped[str | None] = mapped_column(String(32))
    occurred_at: Mapped[datetime | None]
    workstation_id: Mapped[int | None] = mapped_column(
        ForeignKey("workstations.id", ondelete="RESTRICT")
    )
    copyd_version: Mapped[str | None] = mapped_column(String(64))
    copyd_job_id: Mapped[str | None] = mapped_column(String(64), index=True)
    processed_at: Mapped[datetime | None]
    process_error: Mapped[str | None] = mapped_column(String(1000))
