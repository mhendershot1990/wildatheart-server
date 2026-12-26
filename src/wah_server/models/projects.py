"""Projects (dev-docs/02 Projects)."""

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import ProjectStatus
from wah_server.models.shoot import Camera, ProjectDay
from wah_server.models.storage import StorageRoot

if TYPE_CHECKING:
    from wah_server.models.project_fields import ProjectFieldValue

DEFAULT_DESTINATION_TEMPLATE = "Footage/D{day:02}/{camera}/{roll}"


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
    # Pick-lists of ProjectDay and Camera entries (services/shoot_metadata.py).
    project_days: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    cameras: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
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

    def find_day(self, number: int | None, unit: str | None) -> ProjectDay | None:
        """The pick-list's day with this number and unit."""
        key = (number, unit)
        found = (d for d in self.project_days if (d["day_number"], d["unit"]) == key)
        return next((ProjectDay.model_validate(d) for d in found), None)

    def find_camera(self, label: str | None) -> Camera | None:
        """The pick-list's camera with this label."""
        found = (c for c in self.cameras if c["label"] == label)
        return next((Camera.model_validate(c) for c in found), None)
