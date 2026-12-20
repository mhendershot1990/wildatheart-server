"""Admin-defined project fields, their choice options, and each project's values.

Nothing here knows what a field means: a "program" whose options are grouped by "category"
is data. Every field, option attribute and option group becomes a path-template variable
(dev-docs/02).
"""

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint, func, select
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import FieldType


class ProjectField(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "project_fields"
    if TYPE_CHECKING:
        projects_using: Mapped[int]  # column_property at the end of the module

    key: Mapped[str] = mapped_column(String(32), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    field_type: Mapped[FieldType] = mapped_column(str_enum(FieldType))
    required: Mapped[bool] = mapped_column(default=False)
    pattern: Mapped[str | None] = mapped_column(String(200))  # text fields only
    sort_order: Mapped[int] = mapped_column(default=0)
    # Choice fields only: options can belong to one group from a defined list, e.g. a
    # program's category. {<key>.<group_key>} is the chosen option's group code.
    group_key: Mapped[str | None] = mapped_column(String(32))
    group_label: Mapped[str | None] = mapped_column(String(100))
    archived_at: Mapped[datetime | None]

    options: Mapped[list[ProjectFieldOption]] = relationship(
        back_populates="field",
        lazy="selectin",
        order_by="(ProjectFieldOption.sort_order, ProjectFieldOption.value)",
    )
    groups: Mapped[list[ProjectFieldGroup]] = relationship(
        back_populates="field",
        lazy="selectin",
        order_by="(ProjectFieldGroup.sort_order, ProjectFieldGroup.code)",
    )


class ProjectFieldGroup(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """One group of a choice field's options, e.g. the category `01_EVENTS` ("Events")."""

    __tablename__ = "project_field_groups"
    if TYPE_CHECKING:
        projects_using: Mapped[int]  # column_property at the end of the module
    __table_args__ = (
        UniqueConstraint("field_id", "code", name="uq_project_field_groups_field_code"),
    )

    field_id: Mapped[int] = mapped_column(ForeignKey("project_fields.id", ondelete="RESTRICT"))
    code: Mapped[str] = mapped_column(String(64))  # in paths: editable until used
    label: Mapped[str] = mapped_column(String(100))
    sort_order: Mapped[int] = mapped_column(default=0)
    archived_at: Mapped[datetime | None]

    field: Mapped[ProjectField] = relationship(back_populates="groups")


class ProjectFieldOption(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """One choice of a `choice` field, with optional small key/value attributes."""

    __tablename__ = "project_field_options"
    if TYPE_CHECKING:
        projects_using: Mapped[int]  # column_property at the end of the module
    __table_args__ = (
        UniqueConstraint("field_id", "value", name="uq_project_field_options_field_value"),
    )

    field_id: Mapped[int] = mapped_column(ForeignKey("project_fields.id", ondelete="RESTRICT"))
    value: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(100))
    sort_order: Mapped[int] = mapped_column(default=0)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("project_field_groups.id", ondelete="RESTRICT")
    )
    archived_at: Mapped[datetime | None]

    field: Mapped[ProjectField] = relationship(back_populates="options")
    group: Mapped[ProjectFieldGroup | None] = relationship(lazy="joined")

    @property
    def field_key(self) -> str:
        return self.field.key

    @property
    def group_code(self) -> str | None:
        return self.group.code if self.group is not None else None

    @property
    def extras(self) -> dict[str, str]:
        """The option's dotted template values: attributes, and its group under group_key."""
        values = {name: str(value) for name, value in self.attributes.items()}
        if self.group is not None and self.field.group_key:
            values[self.field.group_key] = self.group.code
        return values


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


# How many projects use each, so codes and keys lock once a project depends on them.
def _projects_using(*where: Any) -> Any:
    return (
        select(func.count(ProjectFieldValue.id)).where(*where).correlate_except(ProjectFieldValue)
    ).scalar_subquery()


ProjectField.projects_using = column_property(
    _projects_using(ProjectFieldValue.field_id == ProjectField.id)
)
ProjectFieldOption.projects_using = column_property(
    _projects_using(ProjectFieldValue.option_id == ProjectFieldOption.id)
)
ProjectFieldGroup.projects_using = column_property(
    select(func.count(ProjectFieldValue.id))
    .join(ProjectFieldOption, ProjectFieldOption.id == ProjectFieldValue.option_id)
    .where(ProjectFieldOption.group_id == ProjectFieldGroup.id)
    .correlate_except(ProjectFieldValue, ProjectFieldOption)
    .scalar_subquery()
)
