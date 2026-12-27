"""Clips, media files and clip-metadata pages (dev-docs/04 Clips, Offloads)."""

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.enums import (
    AssetStatus,
    CopyStatus,
    FileRole,
    MetadataSource,
    MetadataStatus,
    PlanState,
)
from wah_server.schemas.offloads import PAGE_LINES
from wah_server.schemas.projects import FPS
from wah_server.schemas.users import Strict

Short = Annotated[str, Field(max_length=100)]


class ClipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    uuid: str
    roll_uuid: str = Field(validation_alias="offload_uuid")
    camera_uuid: str | None
    shoot_day_uuid: str | None
    clip_name: str = Field(validation_alias="name")
    grouping_rule: str
    status: AssetStatus
    codec: str | None
    container: str | None
    width: int | None
    height: int | None
    fps: str | None
    start_tc: str | None
    duration_frames: int | None
    audio_channels: int | None
    camera_model: str | None
    camera_serial: str | None
    reel_name: str | None
    metadata_status: MetadataStatus
    metadata_source: MetadataSource | None
    version: int


class ClipFileOut(BaseModel):
    """One of the clip's card files, its copy on a location, and how safe it is."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    card_relative_path: str
    # The copy to use: under the project folder, or `<location>/<path>` elsewhere. Planned ones
    # too; null when it goes to no location.
    relative_path: str | None
    # On the calling workstation; null if it doesn't mount the location.
    absolute_path: str | None = None
    role: FileRole
    asset_type_key: str | None
    plan_state: PlanState
    copy_status: CopyStatus
    size_bytes: int
    checksum_algo: str | None
    checksum: str | None
    verified_copies: int = 0  # locations and drives holding a matching copy


class ClipProxyOut(BaseModel):
    """The clip's rendered proxy for one render preset (dev-docs/02 assets)."""

    render_preset: str
    render_preset_key: str
    render_preset_label: str
    asset_uuid: str
    status: AssetStatus  # reserved while rendering, written once done
    storage_root: str
    relative_path: str
    root_relative_path: str
    absolute_path: str | None  # on the calling workstation; null if it doesn't mount the root
    size_bytes: int | None
    linked_in_resolve_at: dt.datetime | None


class ClipDetail(ClipOut):
    metadata_json: dict[str, Any] | None
    files: list[ClipFileOut]
    proxies: list[ClipProxyOut]


class ClipUpdate(Strict):
    """Manual corrections; they're never overwritten by a later probe upload."""

    codec: Short | None = None
    width: int | None = Field(default=None, ge=1, le=100_000)
    height: int | None = Field(default=None, ge=1, le=100_000)
    fps: str | None = Field(default=None, pattern=FPS)
    start_tc: str | None = Field(default=None, pattern=r"^\d{2}[:;]\d{2}[:;]\d{2}[:;]\d{2}$")
    duration_frames: int | None = Field(default=None, ge=0)
    audio_channels: int | None = Field(default=None, ge=0, le=128)
    camera_model: Short | None = None
    camera_serial: Short | None = None
    reel_name: Short | None = None


class MediaFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    card_relative_path: str
    role: FileRole
    asset_type_key: str | None
    plan_state: PlanState
    copy_status: CopyStatus
    size_bytes: int
    checksum_algo: str | None
    checksum: str | None
    created_at: dt.datetime


class MediaFilePage(BaseModel):
    items: list[MediaFileOut]
    next_cursor: int | None


class MetadataPage(Strict):
    page: int = Field(ge=1)
    lines: list[dict[str, Any]] = Field(max_length=PAGE_LINES + 2)


class MetadataResult(BaseModel):
    result: Literal["stored", "duplicate", "completed"]
    matched: int
    unmatched: list[str]
