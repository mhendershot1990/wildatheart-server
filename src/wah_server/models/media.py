"""Clips, media files and their verified copies (dev-docs/02 Offloads and files)."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from wah_server.db.base import Base, IdMixin, PublicIdMixin, TimestampMixin, VersionMixin
from wah_server.db.types import str_enum
from wah_server.models.assets import AssetType
from wah_server.models.enums import (
    ClipStatus,
    CopyStatus,
    FileRole,
    MetadataSource,
    MetadataStatus,
    PlanState,
)
from wah_server.models.projects import Roll


class Clip(IdMixin, PublicIdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "clips"
    __table_args__ = (UniqueConstraint("roll_id", "clip_name", name="uq_clips_roll_name"),)

    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), index=True
    )
    roll_id: Mapped[int] = mapped_column(ForeignKey("rolls.id", ondelete="RESTRICT"))
    clip_name: Mapped[str] = mapped_column(String(300))
    grouping_rule: Mapped[str] = mapped_column(String(32))
    rule_version: Mapped[int]
    status: Mapped[ClipStatus] = mapped_column(str_enum(ClipStatus), default=ClipStatus.REGISTERED)
    codec: Mapped[str | None] = mapped_column(String(64))
    container: Mapped[str | None] = mapped_column(String(64))
    width: Mapped[int | None]
    height: Mapped[int | None]
    fps: Mapped[str | None] = mapped_column(String(20))
    start_tc: Mapped[str | None] = mapped_column(String(16))
    duration_frames: Mapped[int | None]
    audio_channels: Mapped[int | None]
    camera_model: Mapped[str | None] = mapped_column(String(100))
    camera_serial: Mapped[str | None] = mapped_column(String(100))
    reel_name: Mapped[str | None] = mapped_column(String(100))
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    metadata_status: Mapped[MetadataStatus] = mapped_column(
        str_enum(MetadataStatus), default=MetadataStatus.PENDING
    )
    metadata_source: Mapped[MetadataSource | None] = mapped_column(str_enum(MetadataSource))

    roll: Mapped[Roll] = relationship(lazy="joined")

    @property
    def roll_uuid(self) -> str:
        return self.roll.uuid

    @property
    def camera_uuid(self) -> str | None:
        return self.roll.camera_uuid

    @property
    def shoot_day_uuid(self) -> str | None:
        return self.roll.shoot_day_uuid


class MediaFile(IdMixin, TimestampMixin, Base):
    """One file of a registered card. `relative_path` is its planned target, if any."""

    __tablename__ = "media_files"
    __table_args__ = (
        UniqueConstraint("roll_id", "card_relative_path", name="uq_media_files_roll_path"),
        Index(
            "uq_media_files_project_target",
            "project_id",
            "relative_path",
            unique=True,
            sqlite_where=text("relative_path IS NOT NULL"),
        ),
        Index("ix_media_files_offload_status", "offload_id", "copy_status"),
    )

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    roll_id: Mapped[int] = mapped_column(ForeignKey("rolls.id", ondelete="RESTRICT"))
    offload_id: Mapped[int] = mapped_column(ForeignKey("offloads.id", ondelete="RESTRICT"))
    clip_id: Mapped[int | None] = mapped_column(
        ForeignKey("clips.id", ondelete="RESTRICT"), index=True
    )
    card_relative_path: Mapped[str] = mapped_column(String(1000))
    relative_path: Mapped[str | None] = mapped_column(String(1000))
    filename: Mapped[str] = mapped_column(String(300))
    extension: Mapped[str] = mapped_column(String(32))
    role: Mapped[FileRole] = mapped_column(str_enum(FileRole))
    asset_type_id: Mapped[int] = mapped_column(
        ForeignKey("asset_types.id", ondelete="RESTRICT"), index=True
    )
    plan_state: Mapped[PlanState] = mapped_column(str_enum(PlanState))
    copy_rule_id: Mapped[int | None] = mapped_column(
        ForeignKey("copy_rules.id", ondelete="RESTRICT")
    )
    path_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("path_profiles.id", ondelete="RESTRICT")
    )
    size_bytes: Mapped[int]
    source_mtime: Mapped[str | None] = mapped_column(String(40))
    checksum_algo: Mapped[str | None] = mapped_column(String(16))
    checksum: Mapped[str | None] = mapped_column(String(128), index=True)
    extra_checksums: Mapped[dict[str, str] | None] = mapped_column(JSON)
    copy_status: Mapped[CopyStatus] = mapped_column(str_enum(CopyStatus))

    asset_type: Mapped[AssetType] = relationship(lazy="joined")

    @property
    def asset_type_key(self) -> str:
        return self.asset_type.key


class FileCopy(IdMixin, TimestampMixin, Base):
    """One verified copy of a media file at one destination attempt."""

    __tablename__ = "file_copies"
    __table_args__ = (
        UniqueConstraint(
            "media_file_id", "offload_destination_id", name="uq_file_copies_file_destination"
        ),
    )

    media_file_id: Mapped[int] = mapped_column(ForeignKey("media_files.id", ondelete="CASCADE"))
    offload_destination_id: Mapped[int] = mapped_column(
        ForeignKey("offload_destinations.id", ondelete="RESTRICT")
    )
    path: Mapped[str] = mapped_column(String(1000))
    checksum: Mapped[str] = mapped_column(String(128))
    verified_at: Mapped[datetime]
