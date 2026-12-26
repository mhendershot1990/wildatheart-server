"""Offloads: one row per card or drive (dev-docs/02). What copies it is in copy_jobs.py."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.copy_jobs import CopyJob
from wah_server.models.enums import (
    CardFormat,
    CardStatus,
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
    # Adds up its copy jobs' (services/copy_job_status.py).
    status: Mapped[OffloadStatus] = mapped_column(
        str_enum(OffloadStatus), default=OffloadStatus.REGISTERING, index=True
    )
    # Copy rows the user made for this offload: config_bodies.workflows.CopyRow, before any
    # workflow's.
    copy_rows: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # Card-relative files or folders the user chose not to copy (whole clips, dev-docs/03).
    excluded_paths: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Source-relative file/folder → the user's tag, a schemas.tags.FileTag (dev-docs/03).
    tags: Mapped[dict[str, dict[str, Any]]] = mapped_column(JSON, default=dict)
    committed_at: Mapped[datetime | None]
    # Files no copy job has taken yet; the card isn't safe to format until there are none.
    waiting_file_count: Mapped[int] = mapped_column(default=0)

    project: Mapped[Project] = relationship(lazy="joined")
    all_jobs: Mapped[list[CopyJob]] = relationship(
        back_populates="offload", order_by="CopyJob.id", cascade="all, delete-orphan"
    )

    @property
    def jobs(self) -> list[CopyJob]:
        """The current attempt's copy jobs."""
        return [job for job in self.all_jobs if job.attempt == self.attempt]

    @property
    def planned_file_count(self) -> int:
        return sum(job.planned_file_count for job in self.jobs)

    @property
    def planned_bytes(self) -> int:
        return sum(job.planned_bytes for job in self.jobs)

    @property
    def project_uuid(self) -> str:
        return self.project.uuid
