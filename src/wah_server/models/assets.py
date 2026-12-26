"""Asset types and path profiles (dev-docs/02)."""

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.enums import ProfileApp, ProfileScope
from wah_server.models.projects import Project
from wah_server.models.storage import StorageRoot

# Code relies on these keys, so they can't be renamed or archived.
SYSTEM_ASSET_TYPES = ("ocf", "proxy")
# The type of the asset holding a card's files that belong to no clip.
CARD_EXTRAS = "card_extras"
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
