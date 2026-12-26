"""Offloads (one row per camera card) and their destinations (dev-docs/02)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.config_kinds import OffloadTemplate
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
    # The offload template picked for it, if any; it decides the rules until the commit.
    template_id: Mapped[int | None] = mapped_column(ForeignKey("config.id", ondelete="RESTRICT"))
    as_is_folder: Mapped[str | None] = mapped_column(String(500))
    # Card-relative files or folders the user chose not to copy (whole clips, dev-docs/03).
    excluded_paths: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Source-relative file/folder → the user's tag, a schemas.tags.FileTag (dev-docs/03).
    tags: Mapped[dict[str, dict[str, Any]]] = mapped_column(JSON, default=dict)
    committed_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    last_event_at: Mapped[datetime | None]

    project: Mapped[Project] = relationship(lazy="joined")
    template: Mapped[OffloadTemplate | None] = relationship()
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

    @property
    def template_uuid(self) -> str | None:
        return self.template.uuid if self.template else None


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
