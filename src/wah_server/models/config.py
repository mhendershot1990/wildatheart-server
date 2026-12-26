"""The studio's setup: one table, one row per item (dev-docs/02 config).

Each kind of item is a class below. They share the table; `body` holds what differs, checked
by the class's Pydantic model whenever it is set. Read values as attributes
(`profile.folder_template`); write them through services/config_store.py.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar, cast, overload

from pydantic import BaseModel
from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint, select, text
from sqlalchemy.orm import (
    Mapped,
    declared_attr,
    mapped_column,
    object_session,
    relationship,
    validates,
)

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.assets import AssetType
from wah_server.models.projects import Project
from wah_server.models.storage import StorageRoot


class ConfigKind(StrEnum):
    PATH_PROFILE = "path_profile"
    OFFLOAD_TEMPLATE = "offload_template"
    PROJECT_FIELD = "project_field"
    RENDER_PRESET = "render_preset"
    JOB_RECIPE = "job_recipe"
    RESOLVE_PROJECT = "resolve_project"
    APP_SETTING = "app_setting"
    FILE_TYPES = "file_types"


class BodyValue[T]:
    """Reads one value of a row's checked body as an attribute; writing goes to the store."""

    def __init__(self, name: str | None = None) -> None:
        self.name = name

    def __set_name__(self, _owner: type, attribute: str) -> None:
        self.name = self.name or attribute

    @overload
    def __get__(self, row: None, owner: type) -> BodyValue[T]: ...
    @overload
    def __get__(self, row: Config, owner: type) -> T: ...
    def __get__(self, row: Config | None, owner: type) -> BodyValue[T] | T:
        if row is None:
            return self
        return getattr(row.data, cast(str, self.name))

    def __set__(self, row: Config, value: T) -> None:
        raise AttributeError(f"change '{self.name}' with config_store.change()")


class Config(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "config"
    __table_args__ = (
        UniqueConstraint("kind", "project_id", "key", name="uq_config_project_key"),
        # SQLite treats NULLs as distinct, so global keys need their own unique index.
        Index(
            "uq_config_global_key",
            "kind",
            "key",
            unique=True,
            sqlite_where=text("project_id IS NULL"),
        ),
        # One main Resolve project per wah project: jobs go there unless told otherwise.
        Index(
            "uq_config_main_resolve_project",
            "project_id",
            unique=True,
            sqlite_where=text(
                "kind = 'resolve_project' AND archived_at IS NULL"
                " AND json_extract(body, '$.is_main') = 1"
            ),
        ),
    )
    KIND: ClassVar[ConfigKind]
    Body: ClassVar[type[BaseModel]]

    # Not called `kind`: a Resolve project has a `kind` (local, cloud) of its own.
    config_kind: Mapped[ConfigKind] = mapped_column("kind", str_enum(ConfigKind))
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    key: Mapped[str] = mapped_column(String(64))
    body: Mapped[dict[str, Any]] = mapped_column(JSON)
    archived_at: Mapped[datetime | None]

    project: Mapped[Project | None] = relationship(lazy="joined")

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:  # noqa: N805 — SQLAlchemy directive
        if "KIND" in vars(cls):
            return {"polymorphic_identity": cls.KIND}
        return {
            "version_id_col": cls.__table__.c.version,
            "polymorphic_on": "config_kind",
        }

    @validates("body")
    def _checked(self, _name: str, body: dict[str, Any]) -> dict[str, Any]:
        """Every write passes here, so a body that doesn't fit its model is never saved."""
        return self.Body.model_validate(body).model_dump(mode="json")

    @property
    def data(self) -> BaseModel:
        """The body as its Pydantic model, parsed once per stored value."""
        source, parsed = getattr(self, "_parsed", (None, None))
        if parsed is None or source is not self.body:
            parsed = self.Body.model_validate(self.body)
            self._parsed = (self.body, parsed)
        return parsed

    @property
    def project_uuid(self) -> str | None:
        return self.project.uuid if self.project else None

    def referenced[T: AssetType | StorageRoot](self, model: type[T], key: str) -> T:
        """The asset type or storage root a body names by key."""
        session = object_session(self)
        if session is None:
            raise RuntimeError(f"config row {self.key} isn't in a session")
        return session.scalars(select(model).where(model.key == key)).one()
