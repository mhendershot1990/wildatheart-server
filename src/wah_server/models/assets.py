"""Asset types, path profiles and project assets (dev-docs/02 Asset types, path profiles…)."""

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import AssetStatus, ProfileApp, ProfileScope
from wah_server.models.projects import Project
from wah_server.models.storage import StorageRoot

# Code relies on these keys, so they can't be renamed or archived.
SYSTEM_ASSET_TYPES = ("ocf", "proxy")
# The reserved global profile whose folder template names a new project's folder.
PROJECT_ROOT = "project_root"


class AssetType(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "asset_types"

    key: Mapped[str] = mapped_column(String(32), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(1000))
    is_system: Mapped[bool] = mapped_column(default=False)
    archived_at: Mapped[datetime | None]


class PathProfile(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "path_profiles"
    __table_args__ = (
        UniqueConstraint("project_id", "key", name="uq_path_profiles_project_key"),
        # SQLite treats NULLs as distinct, so global keys need their own unique index.
        Index(
            "uq_path_profiles_global_key",
            "key",
            unique=True,
            sqlite_where=text("project_id IS NULL"),
        ),
    )

    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), index=True
    )
    key: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(100))
    # Null for folder-only profiles (the project folder, skeleton folders): no files are
    # registered through them, so they can't have a file name template.
    asset_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("asset_types.id", ondelete="RESTRICT")
    )
    folder_template: Mapped[str] = mapped_column(String(500))
    filename_template: Mapped[str | None] = mapped_column(String(200))
    version_padding: Mapped[int] = mapped_column(default=3)
    app: Mapped[ProfileApp] = mapped_column(str_enum(ProfileApp), default=ProfileApp.ANY)
    storage_root_id: Mapped[int] = mapped_column(
        ForeignKey("storage_roots.id", ondelete="RESTRICT")
    )
    scope: Mapped[ProfileScope] = mapped_column(
        str_enum(ProfileScope), default=ProfileScope.PROJECT
    )
    # The static part of the folder is created with every new project (the skeleton).
    create_on_project_start: Mapped[bool] = mapped_column(default=False)
    archived_at: Mapped[datetime | None]

    project: Mapped[Project | None] = relationship(lazy="joined")
    asset_type: Mapped[AssetType | None] = relationship(lazy="joined")
    storage_root: Mapped[StorageRoot] = relationship(lazy="joined")

    @property
    def project_uuid(self) -> str | None:
        return self.project.uuid if self.project else None

    @property
    def asset_type_key(self) -> str | None:
        return self.asset_type.key if self.asset_type else None

    @property
    def storage_root_key(self) -> str:
        return self.storage_root.key


class ProjectAsset(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    """A file a tool created (edit, final, render, proxy …), registered with the server."""

    __tablename__ = "project_assets"
    __table_args__ = (
        UniqueConstraint("project_id", "relative_path", name="uq_project_assets_project_path"),
        Index("ix_project_assets_profile_folder", "project_id", "path_profile_id", "folder"),
    )

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    asset_type_id: Mapped[int] = mapped_column(ForeignKey("asset_types.id", ondelete="RESTRICT"))
    path_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("path_profiles.id", ondelete="RESTRICT")
    )
    # The path actually written, relative to the project root. Never recomputed when a
    # profile changes; `folder` is its parent, kept for version allocation.
    relative_path: Mapped[str] = mapped_column(String(1000))
    folder: Mapped[str] = mapped_column(String(1000))
    # Where the file really is: its storage root and the path from that root's top. For a
    # project-scoped profile that is `<projects.root_path>/<relative_path>`.
    storage_root_id: Mapped[int] = mapped_column(
        ForeignKey("storage_roots.id", ondelete="RESTRICT")
    )
    root_relative_path: Mapped[str] = mapped_column(String(1500))
    version_number: Mapped[int | None]
    status: Mapped[AssetStatus] = mapped_column(str_enum(AssetStatus))
    size_bytes: Mapped[int | None]
    checksum_algo: Mapped[str | None] = mapped_column(String(16))
    checksum: Mapped[str | None] = mapped_column(String(128))
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    created_by_api_key_id: Mapped[int | None] = mapped_column(
        ForeignKey("api_keys.id", ondelete="RESTRICT")
    )
    workstation_id: Mapped[int | None] = mapped_column(
        ForeignKey("workstations.id", ondelete="RESTRICT")
    )
    tool: Mapped[str | None] = mapped_column(String(100))
    reserved_at: Mapped[datetime | None]
    written_at: Mapped[datetime | None]

    project: Mapped[Project] = relationship(lazy="joined")
    asset_type: Mapped[AssetType] = relationship(lazy="joined")
    path_profile: Mapped[PathProfile | None] = relationship(lazy="joined")
    storage_root: Mapped[StorageRoot] = relationship(lazy="joined")

    @property
    def project_uuid(self) -> str:
        return self.project.uuid

    @property
    def storage_root_key(self) -> str:
        return self.storage_root.key

    @property
    def asset_type_key(self) -> str:
        return self.asset_type.key

    @property
    def path_profile_key(self) -> str | None:
        return self.path_profile.key if self.path_profile else None


class ProjectAssetSource(IdMixin, Base):
    """Which clips a tool output was made from (a proxy, a day's dailies …)."""

    __tablename__ = "project_asset_sources"
    __table_args__ = (
        UniqueConstraint("project_asset_id", "clip_id", name="uq_project_asset_sources_asset_clip"),
    )

    project_asset_id: Mapped[int] = mapped_column(
        ForeignKey("project_assets.id", ondelete="CASCADE")
    )
    clip_id: Mapped[int] = mapped_column(ForeignKey("clips.id", ondelete="RESTRICT"), index=True)
