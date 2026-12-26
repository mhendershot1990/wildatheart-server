"""Offloads (one row per camera card), their destinations and the staged manifest (dev-docs/02)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import (
    CardFormat,
    CardStatus,
    DestinationState,
    OffloadLayout,
    OffloadStatus,
)
from wah_server.models.projects import Project
from wah_server.models.shoot import ShootMixin


class Offload(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, ShootMixin, Base):
    """A card in a project. Offloading it again reopens the row as the next attempt."""

    __tablename__ = "offloads"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_offloads_project_name"),)

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(64))  # the roll, e.g. A001
    volume_name: Mapped[str | None] = mapped_column(String(255))
    volume_uuid: Mapped[str | None] = mapped_column(String(64), index=True)
    media_serial: Mapped[str | None] = mapped_column(String(100))
    capacity_bytes: Mapped[int | None]
    card_format: Mapped[CardFormat] = mapped_column(
        str_enum(CardFormat), default=CardFormat.GENERIC
    )
    card_status: Mapped[CardStatus] = mapped_column(
        str_enum(CardStatus), default=CardStatus.REGISTERED
    )
    secured_at: Mapped[datetime | None]

    # Everything below describes the current attempt.
    attempt: Mapped[int] = mapped_column(default=1)
    # The finished attempt before this one, put back if this one is withdrawn before copying.
    previous_attempt: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # wah-copyd jobs of earlier attempts: whatever they still send is ignored.
    past_copy_job_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    workstation_id: Mapped[int | None] = mapped_column(
        ForeignKey("workstations.id", ondelete="RESTRICT")
    )
    started_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    source_root: Mapped[str] = mapped_column(String(500))
    is_reoffload: Mapped[bool] = mapped_column(default=False)
    expected_file_count: Mapped[int] = mapped_column(default=0)
    expected_bytes: Mapped[int] = mapped_column(default=0)
    planned_file_count: Mapped[int] = mapped_column(default=0)
    planned_bytes: Mapped[int] = mapped_column(default=0)
    copy_job_id: Mapped[str | None] = mapped_column(String(64), index=True)
    copyd_version: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[OffloadStatus] = mapped_column(
        str_enum(OffloadStatus), default=OffloadStatus.REGISTERING, index=True
    )
    layout: Mapped[OffloadLayout] = mapped_column(
        str_enum(OffloadLayout), default=OffloadLayout.RULES
    )
    as_is_folder: Mapped[str | None] = mapped_column(String(500))
    # Card-relative files or folders the user chose not to copy (whole clips, dev-docs/03).
    excluded_paths: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Card-relative file/folder → path profile key chosen for that offload only (dev-docs/03).
    profile_overrides: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    committed_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    last_event_at: Mapped[datetime | None]

    project: Mapped[Project] = relationship(lazy="joined")
    all_destinations: Mapped[list[OffloadDestination]] = relationship(
        back_populates="offload", order_by="OffloadDestination.id"
    )

    @property
    def destinations(self) -> list[OffloadDestination]:
        """The current attempt's only: the launcher copies to every one it is given."""
        return [d for d in self.all_destinations if d.offload_attempt == self.attempt]

    @property
    def project_uuid(self) -> str:
        return self.project.uuid


class OffloadDestination(IdMixin, TimestampMixin, Base):
    """One destination root per try; a retry adds a row and keeps the old one."""

    __tablename__ = "offload_destinations"
    # Not unique: a retried attempt reuses wah-copyd's job and destination ids.
    __table_args__ = (
        Index("ix_offload_destinations_copy_ids", "copy_job_id", "copy_destination_id"),
    )

    offload_id: Mapped[int] = mapped_column(
        ForeignKey("offloads.id", ondelete="CASCADE"), index=True
    )
    offload_attempt: Mapped[int]
    label: Mapped[str] = mapped_column(String(100))
    # Null for a shuttle drive.
    storage_root_id: Mapped[int | None] = mapped_column(
        ForeignKey("storage_roots.id", ondelete="RESTRICT")
    )
    destination_path: Mapped[str] = mapped_column(String(500))
    absolute_destination_path: Mapped[str] = mapped_column(String(1000))
    copy_job_id: Mapped[str | None] = mapped_column(String(64))
    copy_destination_id: Mapped[str | None] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(default=1)  # tries within the offload's attempt
    state: Mapped[DestinationState | None] = mapped_column(str_enum(DestinationState))
    verify_mode: Mapped[str | None] = mapped_column(String(16))
    hash_algos: Mapped[list[str] | None] = mapped_column(JSON)
    bytes_copied: Mapped[int | None]
    transfer_log_received_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]

    offload: Mapped[Offload] = relationship(back_populates="all_destinations")


class UploadPage(IdMixin, Base):
    """Which pages of a paged upload arrived, so a resent page is a no-op."""

    __tablename__ = "upload_pages"
    __table_args__ = (
        UniqueConstraint("offload_id", "stream", "page", name="uq_upload_pages_stream_page"),
    )

    offload_id: Mapped[int] = mapped_column(ForeignKey("offloads.id", ondelete="CASCADE"))
    stream: Mapped[str] = mapped_column(String(80))  # "manifest", "transfer_log:<attempt>"
    page: Mapped[int]
    line_count: Mapped[int]


class ManifestLine(IdMixin, Base):
    """A staged manifest line, until the offload is committed."""

    __tablename__ = "manifest_lines"
    __table_args__ = (UniqueConstraint("offload_id", "path", name="uq_manifest_lines_path"),)

    offload_id: Mapped[int] = mapped_column(ForeignKey("offloads.id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(String(1000))
    size_bytes: Mapped[int]
    mtime: Mapped[str | None] = mapped_column(String(40))
