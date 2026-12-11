"""Resolve configuration: project references, render presets, job recipes (dev-docs/10)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, LargeBinary, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, deferred, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.assets import AssetType
from wah_server.models.projects import Project
from wah_server.models.resolve_enums import CloudSyncMode, ResolveDbType, ResolveProjectKind

DEFAULT_RESOLVE_PROJECT_NAME = "{project_code}_{title}"


class ResolveProject(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """Where one wah project's Resolve work happens: a local or a Blackmagic Cloud project."""

    __tablename__ = "resolve_projects"
    __table_args__ = (
        UniqueConstraint("project_id", "key", name="uq_resolve_projects_project_key"),
        # One main Resolve project per wah project: jobs go there unless told otherwise.
        Index(
            "uq_resolve_projects_main",
            "project_id",
            unique=True,
            sqlite_where=text("is_main = 1 AND archived_at IS NULL"),
        ),
    )

    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), index=True
    )
    key: Mapped[str] = mapped_column(String(32))
    label: Mapped[str] = mapped_column(String(100))
    kind: Mapped[ResolveProjectKind] = mapped_column(str_enum(ResolveProjectKind))
    is_main: Mapped[bool] = mapped_column(default=False)
    # A template over the project's variables, filled when a job is sent.
    project_name: Mapped[str] = mapped_column(String(200), default=DEFAULT_RESOLVE_PROJECT_NAME)
    create_if_missing: Mapped[bool] = mapped_column(default=True)
    # Local projects only.
    db_type: Mapped[ResolveDbType | None] = mapped_column(str_enum(ResolveDbType))
    db_name: Mapped[str | None] = mapped_column(String(100))
    db_ip: Mapped[str | None] = mapped_column(String(100))
    folder_path: Mapped[str | None] = mapped_column(String(500))
    # Cloud projects only. The media path is a path profile key, resolved on each worker
    # from its own mounts, so each machine points at its own copy of the media.
    cloud_media_profile: Mapped[str | None] = mapped_column(String(64))
    cloud_sync_mode: Mapped[CloudSyncMode] = mapped_column(
        str_enum(CloudSyncMode), default=CloudSyncMode.NONE
    )
    cloud_is_collab: Mapped[bool] = mapped_column(default=False)
    archived_at: Mapped[datetime | None]

    project: Mapped[Project] = relationship(lazy="joined")

    @property
    def project_uuid(self) -> str:
        return self.project.uuid


class RenderPreset(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """A Resolve render preset, where its output goes and what the output is."""

    __tablename__ = "render_presets"

    key: Mapped[str] = mapped_column(String(32), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    resolve_preset_name: Mapped[str] = mapped_column(String(200))
    asset_type_id: Mapped[int] = mapped_column(ForeignKey("asset_types.id", ondelete="RESTRICT"))
    # A profile key, resolved per project (a project may override the profile).
    path_profile: Mapped[str] = mapped_column(String(64))
    link_as_proxy: Mapped[bool] = mapped_column(default=False)
    # The exported preset (.xml), so workers can ImportRenderPreset when it's missing or
    # its hash changed. Small, and stored in the database so backups include it.
    preset_file: Mapped[bytes | None] = deferred(mapped_column(LargeBinary))
    preset_file_name: Mapped[str | None] = mapped_column(String(200))
    preset_file_sha256: Mapped[str | None] = mapped_column(String(64))
    archived_at: Mapped[datetime | None]

    asset_type: Mapped[AssetType] = relationship(lazy="joined")

    @property
    def asset_type_key(self) -> str:
        return self.asset_type.key


class JobRecipe(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """A named, ordered list of steps; the step types are code, the list is data."""

    __tablename__ = "job_recipes"

    key: Mapped[str] = mapped_column(String(32), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(1000))
    # [{type, options}], validated by schemas.resolve_config.RecipeSteps before writing.
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    archived_at: Mapped[datetime | None]
