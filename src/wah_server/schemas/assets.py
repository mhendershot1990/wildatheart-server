"""Request/response models for asset types, path profiles and project assets."""

import datetime as dt
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from wah_server.models.enums import AssetStatus, ProfileApp, ProfileScope
from wah_server.models.storage import PRIMARY_ROOT
from wah_server.schemas.common import NotNull
from wah_server.schemas.projects import RelativePath
from wah_server.schemas.storage import ROOT_KEY
from wah_server.schemas.users import Strict
from wah_server.templates import validate_filename_template, validate_folder_template

ASSET_TYPE_KEY = r"^[a-z0-9_]{2,32}$"
PROFILE_KEY = r"^[a-z0-9_]{2,64}$"
VARIABLE_NAME = r"^[a-z_]{2,32}$"

FolderTemplate = Annotated[
    str, Field(min_length=1, max_length=500), AfterValidator(validate_folder_template)
]
FilenameTemplate = Annotated[
    str, Field(min_length=1, max_length=200), AfterValidator(validate_filename_template)
]
Label = Annotated[str, Field(min_length=1, max_length=100)]


class AssetTypeCreate(Strict):
    key: str = Field(pattern=ASSET_TYPE_KEY)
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


class PathProfileCreate(Strict):
    key: str = Field(pattern=PROFILE_KEY)
    label: Label
    asset_type: str | None = Field(
        default=None,
        pattern=ASSET_TYPE_KEY,
        description="Asset type key; leave out for a folder-only profile (no file names).",
    )
    folder_template: FolderTemplate
    filename_template: FilenameTemplate | None = None
    version_padding: int = Field(default=3, ge=1, le=6)
    app: ProfileApp = ProfileApp.ANY
    storage_root: str = Field(default=PRIMARY_ROOT, pattern=ROOT_KEY, description="Root key.")
    scope: ProfileScope = Field(
        default=ProfileScope.PROJECT,
        description="`project`: under the project folder; `root`: directly under the root.",
    )
    create_on_project_start: bool = Field(
        default=False, description="Create the folder's fixed part with every new project."
    )


class PathProfileUpdate(Strict):
    label: Annotated[Label | None, NotNull] = None
    folder_template: Annotated[FolderTemplate | None, NotNull] = None
    filename_template: FilenameTemplate | None = None
    version_padding: Annotated[int | None, NotNull] = Field(default=None, ge=1, le=6)
    app: Annotated[ProfileApp | None, NotNull] = None
    storage_root: Annotated[str | None, NotNull] = Field(default=None, pattern=ROOT_KEY)
    scope: Annotated[ProfileScope | None, NotNull] = None
    create_on_project_start: Annotated[bool | None, NotNull] = None


class PathProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str | None
    key: str
    label: str
    asset_type_key: str | None
    folder_template: str
    filename_template: str | None
    version_padding: int
    app: ProfileApp
    storage_root_key: str
    scope: ProfileScope
    create_on_project_start: bool
    archived_at: dt.datetime | None
    version: int


VariableValue = Annotated[str, Field(min_length=1, max_length=200)] | int


class ResolveRequest(Strict):
    profile: str = Field(pattern=PROFILE_KEY)
    variables: dict[Annotated[str, Field(pattern=VARIABLE_NAME)], VariableValue] = Field(
        default_factory=dict
    )
    tool: str | None = Field(default=None, max_length=100)


class ResolveOut(BaseModel):
    profile: str
    storage_root: str = Field(description="Key of the storage root the path is on.")
    scope: ProfileScope
    relative_path: str = Field(
        description="Relative to the project folder (scope `project`) or the root (`root`)."
    )
    folder: str
    root_relative_path: str = Field(description="Relative to the top of the storage root.")
    absolute_path: str | None = Field(
        description="On the calling workstation; null when no workstation is identified."
    )
    version_number: int | None
    asset_uuid: str | None = Field(description="Reserved asset, when a version was allocated.")


class AssetCreate(Strict):
    asset_type: str = Field(pattern=ASSET_TYPE_KEY)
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
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str
    asset_type_key: str
    path_profile_key: str | None
    relative_path: str
    storage_root_key: str
    root_relative_path: str
    version_number: int | None
    status: AssetStatus
    size_bytes: int | None
    checksum_algo: str | None
    checksum: str | None
    tool: str | None
    reserved_at: dt.datetime | None
    written_at: dt.datetime | None
    created_at: dt.datetime
    version: int
