"""Assets and where their files are (dev-docs/02 Assets)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ColumnElement, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.assets import AssetType
from wah_server.models.config_kinds import PathTemplate, RenderPreset
from wah_server.models.copy_jobs import OffloadDestination
from wah_server.models.enums import (
    AssetStatus,
    CopyStatus,
    FileRole,
    MetadataSource,
    MetadataStatus,
    PlanState,
)
from wah_server.models.offloads import Offload
from wah_server.models.projects import Project
from wah_server.models.shoot import ShootMixin
from wah_server.models.storage import StorageRoot

# The grouping_rule of the one asset per card that holds its own index files.
LOOSE = "loose"
# Grouping rules of assets that aren't clips: documents, project files, Mac packages.
NOT_CLIPS = (LOOSE, "file", "package")


class Asset(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, ShootMixin, Base):
    """One clip from a card, one file a tool made, or a card's loose files."""

    __tablename__ = "assets"
    __table_args__ = (
        Index(
            "uq_assets_offload_name",
            "offload_id",
            "name",
            unique=True,
            sqlite_where=text(f"grouping_rule != '{LOOSE}'"),
        ),
        Index("ix_assets_project_type", "project_id", "asset_type_id"),
        Index("ix_assets_template_folder", "project_id", "path_template_id", "folder"),
    )

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    # Null only for something skipped that nobody tagged.
    asset_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("asset_types.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(300))
    status: Mapped[AssetStatus] = mapped_column(
        str_enum(AssetStatus), default=AssetStatus.REGISTERED
    )
    version_number: Mapped[int | None]

    # From a card (null for tool outputs).
    offload_id: Mapped[int | None] = mapped_column(ForeignKey("offloads.id", ondelete="RESTRICT"))
    grouping_rule: Mapped[str | None] = mapped_column(String(32))
    rule_version: Mapped[int | None]
    roll: Mapped[str | None] = mapped_column(String(64))  # the card's, or its folder's

    codec: Mapped[str | None] = mapped_column(String(64))
    container: Mapped[str | None] = mapped_column(String(64))
    width: Mapped[int | None]
    height: Mapped[int | None]
    fps: Mapped[str | None] = mapped_column(String(20))
    start_tc: Mapped[str | None] = mapped_column(String(16))
    duration_frames: Mapped[int | None]
    audio_channels: Mapped[int | None]
    reel_name: Mapped[str | None] = mapped_column(String(100))
    # Image sequences: the frames themselves are rows in asset_files.
    first_frame: Mapped[int | None]
    last_frame: Mapped[int | None]
    frame_count: Mapped[int | None]
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    metadata_status: Mapped[MetadataStatus | None] = mapped_column(str_enum(MetadataStatus))
    metadata_source: Mapped[MetadataSource | None] = mapped_column(str_enum(MetadataSource))

    # What it was made from. An output of several clips has only its job.
    source_asset_id: Mapped[int | None] = mapped_column(
        ForeignKey("assets.id", ondelete="RESTRICT"), index=True
    )
    resolve_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("resolve_jobs.id", ondelete="RESTRICT"), index=True
    )
    render_preset_id: Mapped[int | None] = mapped_column(
        ForeignKey("config.id", ondelete="RESTRICT")
    )
    is_proxy: Mapped[bool] = mapped_column(default=False)  # of its source clip
    linked_in_resolve_at: Mapped[datetime | None]

    # A tool's output: how its path was chosen, and by whom.
    path_template_id: Mapped[int | None] = mapped_column(
        ForeignKey("config.id", ondelete="RESTRICT")
    )
    folder: Mapped[str | None] = mapped_column(String(1000))  # for version allocation
    tool: Mapped[str | None] = mapped_column(String(100))
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    created_by_api_key_id: Mapped[int | None] = mapped_column(
        ForeignKey("access_tokens.id", ondelete="RESTRICT")
    )
    workstation_id: Mapped[int | None] = mapped_column(
        ForeignKey("workstations.id", ondelete="RESTRICT")
    )
    reserved_at: Mapped[datetime | None]
    written_at: Mapped[datetime | None]

    project: Mapped[Project] = relationship(lazy="joined")
    asset_type: Mapped[AssetType | None] = relationship(lazy="joined")
    offload: Mapped[Offload | None] = relationship(lazy="joined")
    path_template: Mapped[PathTemplate | None] = relationship(
        lazy="joined", foreign_keys=[path_template_id]
    )
    render_preset: Mapped[RenderPreset | None] = relationship(foreign_keys=[render_preset_id])
    source: Mapped[Asset | None] = relationship(
        remote_side="Asset.id", lazy="selectin", join_depth=1
    )
    # The one file of a tool's output; null for card assets.
    output: Mapped[AssetFile | None] = relationship(
        primaryjoin="and_(AssetFile.asset_id == Asset.id, AssetFile.offload_id.is_(None))",
        viewonly=True,
        lazy="selectin",
    )

    @property
    def project_uuid(self) -> str:
        return self.project.uuid

    @property
    def asset_type_key(self) -> str | None:
        return self.asset_type.key if self.asset_type else None

    @property
    def path_template_key(self) -> str | None:
        return self.path_template.key if self.path_template else None

    @property
    def offload_uuid(self) -> str | None:
        return self.offload.uuid if self.offload else None

    @property
    def roll_name(self) -> str:
        """{roll} in paths (empty for tool outputs)."""
        return self.roll or ""

    @property
    def source_uuid(self) -> str | None:
        return self.source.uuid if self.source else None


def is_clip() -> ColumnElement[bool]:
    """Assets that are clips (tool outputs have no grouping rule)."""
    return Asset.grouping_rule.not_in(NOT_CLIPS)


class AssetFile(IdMixin, TimestampMixin, Base):
    """One file in one place: on the card, at a destination, or where a tool wrote it.

    The card row holds the source checksum and how safe the file is. Each copy is a row of its
    own that points back to it, made when the copy is planned. A skipped file is just its card
    row.
    """

    __tablename__ = "asset_files"
    __table_args__ = (
        UniqueConstraint("offload_id", "card_relative_path", name="uq_asset_files_card_path"),
        UniqueConstraint(
            "source_file_id", "offload_destination_id", name="uq_asset_files_source_destination"
        ),
        # Two tool files may never be meant for the same place in a project.
        Index(
            "uq_asset_files_project_path",
            "project_id",
            "relative_path",
            unique=True,
            sqlite_where=text("relative_path IS NOT NULL AND offload_id IS NULL"),
        ),
        Index("ix_asset_files_place", "storage_root_id", "path"),
        Index("ix_asset_files_offload_status", "offload_id", "copy_status"),
    )

    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="RESTRICT"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    asset_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("asset_types.id", ondelete="RESTRICT"), index=True
    )
    filename: Mapped[str] = mapped_column(String(300))
    extension: Mapped[str] = mapped_column(String(32))
    role: Mapped[FileRole] = mapped_column(str_enum(FileRole))
    # A tool's file in the project folder: its path there.
    relative_path: Mapped[str | None] = mapped_column(String(1000))
    size_bytes: Mapped[int | None]
    checksum_algo: Mapped[str | None] = mapped_column(String(16))
    checksum: Mapped[str | None] = mapped_column(String(128), index=True)

    # The card row.
    offload_id: Mapped[int | None] = mapped_column(ForeignKey("offloads.id", ondelete="RESTRICT"))
    attempt: Mapped[int | None]  # the offload attempt whose manifest last listed the file
    card_relative_path: Mapped[str | None] = mapped_column(String(1000))
    source_mtime: Mapped[str | None] = mapped_column(String(40))
    extra_checksums: Mapped[dict[str, str] | None] = mapped_column(JSON)
    plan_state: Mapped[PlanState | None] = mapped_column(str_enum(PlanState))
    # A copy's own: expected, then copied.
    copy_status: Mapped[CopyStatus | None] = mapped_column(str_enum(CopyStatus))
    # A planned copy: the path template that gave its place.
    path_template_id: Mapped[int | None] = mapped_column(
        ForeignKey("config.id", ondelete="RESTRICT")
    )
    # The copy job that takes it in place. What a job copies is in its destinations' rows.
    copy_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("copy_jobs.id", ondelete="SET NULL"), index=True
    )

    # What the last attempt's plan and result were, to put back if this one is withdrawn.
    before_attempt: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))

    # A copy, or a tool's file: the storage root (null: a shuttle drive) and the path on it.
    source_file_id: Mapped[int | None] = mapped_column(
        ForeignKey("asset_files.id", ondelete="CASCADE")
    )
    offload_destination_id: Mapped[int | None] = mapped_column(
        ForeignKey("offload_destinations.id", ondelete="RESTRICT"), index=True
    )
    storage_root_id: Mapped[int | None] = mapped_column(
        ForeignKey("storage_roots.id", ondelete="RESTRICT")
    )
    path: Mapped[str | None] = mapped_column(String(1500))
    verified_at: Mapped[datetime | None]

    asset: Mapped[Asset] = relationship(foreign_keys=[asset_id])
    asset_type: Mapped[AssetType | None] = relationship(lazy="joined")
    storage_root: Mapped[StorageRoot | None] = relationship(lazy="joined")
    offload_destination: Mapped[OffloadDestination | None] = relationship()

    @property
    def asset_type_key(self) -> str | None:
        return self.asset_type.key if self.asset_type else None

    @property
    def destination(self) -> str | None:
        """A copy's destination, by label."""
        return self.offload_destination.label if self.offload_destination else None

    @property
    def storage_root_key(self) -> str | None:
        return self.storage_root.key if self.storage_root else None
