"""Offloads, their destinations and the staged manifest (dev-docs/02 Offloads and files)."""

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import DestinationState, OffloadLayout, OffloadStatus
from wah_server.models.projects import Project, Roll


class Offload(IdMixin, PublicIdMixin, TimestampMixin, Base):
    __tablename__ = "offloads"

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    roll_id: Mapped[int] = mapped_column(ForeignKey("rolls.id", ondelete="RESTRICT"), index=True)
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
        str_enum(OffloadLayout), default=OffloadLayout.RULES, server_default="rules"
    )
    as_is_folder: Mapped[str | None] = mapped_column(String(500))
    # Card-relative files or folders the user chose not to copy (whole clips, dev-docs/03).
    excluded_paths: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    # Card-relative file/folder → path profile key chosen for that offload only (dev-docs/03).
    profile_overrides: Mapped[dict[str, str]] = mapped_column(
        JSON, default=dict, server_default="{}"
    )
    committed_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    last_event_at: Mapped[datetime | None]

    project: Mapped[Project] = relationship(lazy="joined")
    roll: Mapped[Roll] = relationship(lazy="joined")
    destinations: Mapped[list[OffloadDestination]] = relationship(
        back_populates="offload", order_by="OffloadDestination.id"
    )

    @property
    def project_uuid(self) -> str:
        return self.project.uuid

    @property
    def roll_uuid(self) -> str:
        return self.roll.uuid

    @property
    def roll_name(self) -> str:
        return self.roll.name

    @property
    def camera_uuid(self) -> str | None:
        return self.roll.camera_uuid

    @property
    def shoot_day_uuid(self) -> str | None:
        return self.roll.shoot_day_uuid


class OffloadDestination(IdMixin, TimestampMixin, Base):
    """One destination root per attempt; a retry adds a row and keeps the old one."""

    __tablename__ = "offload_destinations"
    # Not unique: a retried attempt reuses wah-copyd's job and destination ids.
    __table_args__ = (
        Index("ix_offload_destinations_copy_ids", "copy_job_id", "copy_destination_id"),
    )

    offload_id: Mapped[int] = mapped_column(
        ForeignKey("offloads.id", ondelete="CASCADE"), index=True
    )
    label: Mapped[str] = mapped_column(String(100))
    destination_path: Mapped[str] = mapped_column(String(500))
    absolute_destination_path: Mapped[str] = mapped_column(String(1000))
    copy_job_id: Mapped[str | None] = mapped_column(String(64))
    copy_destination_id: Mapped[str | None] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(default=1)
    state: Mapped[DestinationState | None] = mapped_column(str_enum(DestinationState))
    verify_mode: Mapped[str | None] = mapped_column(String(16))
    hash_algos: Mapped[list[str] | None] = mapped_column(JSON)
    bytes_copied: Mapped[int | None]
    transfer_log_received_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]

    offload: Mapped[Offload] = relationship(back_populates="destinations")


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
