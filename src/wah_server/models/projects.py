"""Projects, shoot days, cameras and rolls (dev-docs/02 Projects and shoot metadata)."""

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import CardFormat, ProjectStatus, RollStatus
from wah_server.models.storage import StorageRoot

if TYPE_CHECKING:
    from wah_server.models.project_fields import ProjectFieldValue

DEFAULT_DESTINATION_TEMPLATE = "Footage/D{day:02}/{camera}/{roll}"
DEFAULT_UNIT = "Main"


class Project(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("required_copies >= 1", name="required_copies_min"),
        UniqueConstraint("storage_root_id", "root_path", name="uq_projects_storage_root_path"),
    )

    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    client: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[ProjectStatus] = mapped_column(
        str_enum(ProjectStatus), default=ProjectStatus.ACTIVE
    )
    # The project folder, relative to its storage root. Stored, not recomputed: it follows
    # the code and fields only until the project has files (services/project_refile.py).
    storage_root_id: Mapped[int] = mapped_column(
        ForeignKey("storage_roots.id", ondelete="RESTRICT")
    )
    root_path: Mapped[str] = mapped_column(String(500))
    default_fps: Mapped[str | None] = mapped_column(String(20))  # rational, e.g. 24000/1001
    required_copies: Mapped[int] = mapped_column(default=2)
    destination_template: Mapped[str] = mapped_column(
        String(500), default=DEFAULT_DESTINATION_TEMPLATE
    )
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    archived_at: Mapped[datetime | None]
    deleted_at: Mapped[datetime | None]

    if TYPE_CHECKING:
        has_files: Mapped[bool]  # column_property in models/__init__.py

    storage_root: Mapped[StorageRoot] = relationship(lazy="joined")
    field_values: Mapped[list[ProjectFieldValue]] = relationship(
        lazy="selectin", cascade="all, delete-orphan"
    )

    @property
    def storage_root_key(self) -> str:
        return self.storage_root.key

    @property
    def fields(self) -> dict[str, str]:
        """Custom field values by field key, as stored (canonical text)."""
        return {v.field.key: v.value for v in sorted(self.field_values, key=lambda v: v.field.key)}


class ShootDay(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "shoot_days"
    __table_args__ = (
        UniqueConstraint("project_id", "day_number", "unit", name="uq_shoot_days_project_day_unit"),
    )

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    day_number: Mapped[int]
    date: Mapped[date | None]
    # NOT NULL so the unique constraint holds: SQLite treats NULLs as distinct.
    unit: Mapped[str] = mapped_column(String(50), default=DEFAULT_UNIT)
    # Optional name for the day/session in paths ({session}), e.g. `S01` or `Interview-Ana`.
    label: Mapped[str | None] = mapped_column(String(64))
    notes: Mapped[str | None] = mapped_column(String(2000))

    project: Mapped[Project] = relationship(lazy="joined")

    @property
    def project_uuid(self) -> str:
        return self.project.uuid


class Camera(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "cameras"
    __table_args__ = (UniqueConstraint("project_id", "label", name="uq_cameras_project_label"),)

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    label: Mapped[str] = mapped_column(String(20))
    make: Mapped[str | None] = mapped_column(String(100))
    model: Mapped[str | None] = mapped_column(String(100))
    serial: Mapped[str | None] = mapped_column(String(100))

    project: Mapped[Project] = relationship(lazy="joined")

    @property
    def project_uuid(self) -> str:
        return self.project.uuid


class Roll(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "rolls"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_rolls_project_name"),)

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    camera_id: Mapped[int | None] = mapped_column(
        ForeignKey("cameras.id", ondelete="RESTRICT"), index=True
    )
    shoot_day_id: Mapped[int | None] = mapped_column(
        ForeignKey("shoot_days.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(64))
    volume_name: Mapped[str | None] = mapped_column(String(255))
    volume_uuid: Mapped[str | None] = mapped_column(String(64), index=True)
    media_serial: Mapped[str | None] = mapped_column(String(100))
    capacity_bytes: Mapped[int | None]
    card_format: Mapped[CardFormat] = mapped_column(str_enum(CardFormat))
    status: Mapped[RollStatus] = mapped_column(str_enum(RollStatus), default=RollStatus.REGISTERED)
    secured_at: Mapped[datetime | None]

    project: Mapped[Project] = relationship(lazy="joined")
    camera: Mapped[Camera | None] = relationship(lazy="joined")
    shoot_day: Mapped[ShootDay | None] = relationship(lazy="joined")

    @property
    def project_uuid(self) -> str:
        return self.project.uuid

    @property
    def camera_uuid(self) -> str | None:
        return self.camera.uuid if self.camera else None

    @property
    def shoot_day_uuid(self) -> str | None:
        return self.shoot_day.uuid if self.shoot_day else None
