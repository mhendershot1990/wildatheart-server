"""Request/response models for asset types, path templates and assets."""

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.config_bodies import PathTemplateBody
from wah_server.models.config_bodies.base import KEY, PATH_TEMPLATE_KEY, Label
from wah_server.models.config_bodies.paths import FileNameTemplate, FolderTemplate
from wah_server.models.enums import (
    AssetStatus,
    CopyStatus,
    FileRole,
    PathType,
    PlanState,
)
from wah_server.schemas.common import NotNull
from wah_server.schemas.projects import RelativePath
from wah_server.schemas.storage import ROOT_KEY
from wah_server.schemas.users import Strict

VARIABLE_NAME = r"^[a-z_]{2,32}$"


class AssetTypeCreate(Strict):
    key: str = Field(pattern=KEY)
    label: Label
    description: str | None = Field(default=None, max_length=1000)


class AssetTypeUpdate(Strict):
    label: Annotated[Label | None, NotNull] = None
    description: str | None = Field(default=None, max_length=1000)


class AssetTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    key: str
    label: str
    description: str | None
    is_system: bool
    archived_at: dt.datetime | None
    version: int


class _PathTemplateKey(Strict):
    key: str = Field(pattern=PATH_TEMPLATE_KEY)


class PathTemplateCreate(PathTemplateBody, _PathTemplateKey):
    """A new path template; the key comes first in exported files."""


class PathTemplateUpdate(Strict):
    """The type is permanent: presets, workflows and settings rely on it."""

    label: Annotated[Label | None, NotNull] = None
    folder: Annotated[FolderTemplate | None, NotNull] = None
    file_name: FileNameTemplate | None = None
    storage_root: Annotated[str | None, NotNull] = Field(default=None, pattern=ROOT_KEY)
    create_on_project_start: Annotated[bool | None, NotNull] = None


class PathTemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str | None
    key: str
    label: str
    type: PathType
    storage_root_key: str
    folder: str
    file_name: str | None
    create_on_project_start: bool
    archived_at: dt.datetime | None
    version: int


VariableValue = Annotated[str, Field(min_length=1, max_length=200)] | int


class ResolveRequest(Strict):
    path_template: str = Field(pattern=PATH_TEMPLATE_KEY)
    asset_type: str | None = Field(
        default=None,
        pattern=KEY,
        description="What the file is. Needed with {version}.",
    )
    variables: dict[Annotated[str, Field(pattern=VARIABLE_NAME)], VariableValue] = Field(
        default_factory=dict
    )
    tool: str | None = Field(default=None, max_length=100)


class ResolveOut(BaseModel):
    path_template: str
    storage_root: str = Field(description="Key of the storage root the path is on.")
    relative_path: str = Field(
        description="Relative to the project folder, or to the top of the root when outside it."
    )
    folder: str
    root_relative_path: str = Field(description="Relative to the top of the storage root.")
    absolute_path: str | None = Field(
        description="On the calling workstation; null when no workstation is identified."
    )
    version_number: int | None
    asset_uuid: str | None = Field(description="Reserved asset, when a version was allocated.")


class AssetCreate(Strict):
    asset_type: str = Field(pattern=KEY)
    relative_path: RelativePath
    size_bytes: int | None = Field(default=None, ge=0)
    checksum_algo: str | None = Field(default=None, max_length=16)
    checksum: str | None = Field(default=None, max_length=128)
    tool: str | None = Field(default=None, max_length=100)


class AssetUpdate(Strict):
    status: AssetStatus
    size_bytes: int | None = Field(default=None, ge=0)
    checksum_algo: str | None = Field(default=None, max_length=16)
    checksum: str | None = Field(default=None, max_length=128)


class AssetOut(BaseModel):
    """A clip from a card, a card's loose files, or a file a tool made."""

    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str
    name: str
    asset_type_key: str | None = Field(description="Null only when skipped untagged.")
    status: AssetStatus
    version_number: int | None
    offload_uuid: str | None = Field(description="The card it came from; null for tool outputs.")
    source_uuid: str | None = Field(description="The asset it was made from.")

    camera_label: str | None
    camera_make: str | None
    camera_model: str | None
    camera_serial: str | None
    project_day: int | None
    project_date: dt.date | None
    unit: str | None
    session: str | None

    codec: str | None
    container: str | None
    width: int | None
    height: int | None
    fps: str | None
    start_tc: str | None
    duration_frames: int | None
    audio_channels: int | None
    reel_name: str | None
    first_frame: int | None
    last_frame: int | None
    frame_count: int | None

    # A tool's file; null for card assets, whose files are in the detail.
    path_template_key: str | None
    relative_path: str | None = Field(
        default=None, description="In the project folder; null when it is somewhere else."
    )
    storage_root_key: str | None = None
    root_relative_path: str | None = None
    size_bytes: int | None = None
    checksum_algo: str | None = None
    checksum: str | None = None
    tool: str | None
    reserved_at: dt.datetime | None
    written_at: dt.datetime | None

    created_at: dt.datetime
    version: int


type FilePlace = Literal["card", "copy", "output"]


class AssetFileOut(BaseModel):
    """One file in one place: on the card, a copy of it (`expected` until it is made), or where
    a tool wrote it."""

    model_config = ConfigDict(from_attributes=True)

    place: FilePlace = "card"
    role: FileRole
    asset_type_key: str | None
    filename: str
    card_relative_path: str | None
    relative_path: str | None = Field(description="Tool files: the path in the project folder.")
    destination: str | None = Field(description="Copies: the destination's label.")
    storage_root_key: str | None = Field(description="Null on the card and on shuttle drives.")
    path: str | None = Field(description="From the top of the storage root, or on the shuttle.")
    absolute_path: str | None = Field(
        default=None, description="On the calling workstation; null if it isn't mounted there."
    )
    plan_state: PlanState | None
    copy_status: CopyStatus | None
    size_bytes: int | None
    checksum_algo: str | None
    checksum: str | None
    verified_at: dt.datetime | None


class AssetDetail(AssetOut):
    metadata_json: dict[str, Any] | None
    files: list[AssetFileOut]
    derived: list[AssetOut] = Field(description="What was made from it, e.g. proxies.")
