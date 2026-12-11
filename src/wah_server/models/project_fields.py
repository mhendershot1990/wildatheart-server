"""Admin-defined project fields, their choice options, and each project's values.

Nothing here knows what a field means: a "program" with a "category" attribute is data.
Every field (and option attribute) becomes a path-template variable (dev-docs/02).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import FieldType


class ProjectField(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "project_fields"

    key: Mapped[str] = mapped_column(String(32), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    field_type: Mapped[FieldType] = mapped_column(str_enum(FieldType))
    required: Mapped[bool] = mapped_column(default=False)
    pattern: Mapped[str | None] = mapped_column(String(200))  # text fields only
    sort_order: Mapped[int] = mapped_column(default=0)
    archived_at: Mapped[datetime | None]

    options: Mapped[list[ProjectFieldOption]] = relationship(
        back_populates="field",
        lazy="selectin",
        order_by="(ProjectFieldOption.sort_order, ProjectFieldOption.value)",
    )


class ProjectFieldOption(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """One choice of a `choice` field, with optional small key/value attributes."""

    __tablename__ = "project_field_options"
    __table_args__ = (
        UniqueConstraint("field_id", "value", name="uq_project_field_options_field_value"),
    )

    field_id: Mapped[int] = mapped_column(ForeignKey("project_fields.id", ondelete="RESTRICT"))
    value: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(100))
    sort_order: Mapped[int] = mapped_column(default=0)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    archived_at: Mapped[datetime | None]

    field: Mapped[ProjectField] = relationship(back_populates="options")

    @property
    def field_key(self) -> str:
        return self.field.key


class ProjectFieldValue(IdMixin, TimestampMixin, Base):
    """A project's value for one field, stored as canonical text (ISO date, plain number)."""

    __tablename__ = "project_field_values"
    __table_args__ = (
        UniqueConstraint("project_id", "field_id", name="uq_project_field_values_project_field"),
    )

    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    field_id: Mapped[int] = mapped_column(ForeignKey("project_fields.id", ondelete="RESTRICT"))
    value: Mapped[str] = mapped_column(String(500))
    option_id: Mapped[int | None] = mapped_column(
        ForeignKey("project_field_options.id", ondelete="RESTRICT")
    )

    field: Mapped[ProjectField] = relationship(lazy="joined")
    option: Mapped[ProjectFieldOption | None] = relationship(lazy="joined")
