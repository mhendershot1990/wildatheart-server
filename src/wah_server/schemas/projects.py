"""Request/response models for projects, shoot days and cameras.

`datetime` is imported as a module because a field named `date` would shadow the type.
"""

import datetime as dt
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from wah_server.models.enums import ProjectStatus, RollStatus
from wah_server.models.projects import DEFAULT_UNIT
from wah_server.paths import normalize_relative_path
from wah_server.schemas.common import NotNull
from wah_server.schemas.project_fields import FieldValue
from wah_server.schemas.users import Strict
from wah_server.templates import validate_folder_template

RelativePath = Annotated[
    str, Field(min_length=1, max_length=500), AfterValidator(normalize_relative_path)
]
DestinationTemplate = Annotated[
    str, Field(min_length=1, max_length=500), AfterValidator(validate_folder_template)
]
PROJECT_CODE = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$"
FPS = r"^[1-9][0-9]{0,5}(/[1-9][0-9]{0,5})?$"  # rational: 25, 24000/1001
CAMERA_LABEL = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,19}$"
# {session} in paths: one plain segment.
DAY_LABEL = r"^[A-Za-z0-9][A-Za-z0-9 _.+-]{0,63}$"


class ProjectCreate(Strict):
    code: str = Field(pattern=PROJECT_CODE)
    name: str = Field(min_length=1, max_length=200)
    client: str | None = Field(default=None, max_length=200)
    root_path: RelativePath | None = Field(
        default=None,
        description="Admins only: the folder relative to its storage root. Default: the "
        "project_root profile's template, filled in once and stored.",
    )
    default_fps: str | None = Field(default=None, pattern=FPS)
    required_copies: int = Field(default=2, ge=1, le=10)
    destination_template: DestinationTemplate | None = Field(
        default=None, description="Deprecated: default the global ocf profile's template."
    )
    fields: dict[str, FieldValue] = Field(
        default_factory=dict, description="Custom project field values by key."
    )


class ProjectFolderPreviewRequest(Strict):
    """The New project form so far: any part may still be empty."""

    code: str | None = Field(default=None, max_length=32)
    name: str | None = Field(default=None, max_length=200)
    root_path: RelativePath | None = None
    fields: dict[str, FieldValue] = Field(default_factory=dict)


class ProjectFolderPreview(BaseModel):
    storage_root: str = Field(description="Key of the drive the project folder is on.")
    storage_root_label: str
    root_path: str | None = Field(
        description="The folder from the top of the drive; null until nothing is missing."
    )
    missing: list[str] = Field(description="Template values not given yet, e.g. program.")
    problem: str | None = Field(description="Why these values can't make a folder, if so.")
    taken: bool = Field(description="Another project already uses this folder.")
    suggested_code: str | None = Field(
        default=None,
        description="The next code from the project code template; null without a template "
        "or while a value it needs is missing. Only a suggestion: the code stays editable.",
    )


class ProjectUpdate(Strict):
    code: Annotated[str | None, NotNull] = Field(
        default=None, pattern=PROJECT_CODE, description="Until the project has files."
    )
    root_path: Annotated[RelativePath | None, NotNull] = Field(
        default=None,
        description="Admins only, until the project has files. Without it, the folder follows "
        "the project_root template while the project has no files.",
    )
    name: Annotated[str | None, NotNull] = Field(default=None, min_length=1, max_length=200)
    client: str | None = Field(default=None, max_length=200)
    default_fps: str | None = Field(default=None, pattern=FPS)
    required_copies: Annotated[int | None, NotNull] = Field(default=None, ge=1, le=10)
    destination_template: Annotated[DestinationTemplate | None, NotNull] = None
    fields: Annotated[dict[str, FieldValue | None] | None, NotNull] = Field(
        default=None, description="Field values to set; null clears one. Files never move."
    )


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    code: str
    name: str
    client: str | None
    status: ProjectStatus
    storage_root_key: str
    root_path: str = Field(description="The project folder, relative to its storage root.")
    has_files: bool = Field(description="Once true, the code and folder are fixed.")
    default_fps: str | None
    required_copies: int
    destination_template: str
    fields: dict[str, str]
    archived_at: dt.datetime | None
    created_at: dt.datetime
    updated_at: dt.datetime
    version: int


class ProjectDetail(ProjectOut):
    rolls_total: int
    rolls_by_status: dict[RollStatus, int]


class ShootDayCreate(Strict):
    day_number: int = Field(ge=1, le=9999)
    date: dt.date | None = None
    unit: str = Field(default=DEFAULT_UNIT, min_length=1, max_length=50)
    label: str | None = Field(
        default=None, pattern=DAY_LABEL, description="{session} in paths; default the day number."
    )
    notes: str | None = Field(default=None, max_length=2000)


class ShootDayUpdate(Strict):
    day_number: Annotated[int | None, NotNull] = Field(default=None, ge=1, le=9999)
    date: dt.date | None = None
    unit: Annotated[str | None, NotNull] = Field(default=None, min_length=1, max_length=50)
    label: str | None = Field(default=None, pattern=DAY_LABEL)
    notes: str | None = Field(default=None, max_length=2000)


class ShootDayOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str
    day_number: int
    date: dt.date | None
    unit: str
    label: str | None
    notes: str | None
    version: int


class CameraCreate(Strict):
    label: str = Field(pattern=CAMERA_LABEL)
    make: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    serial: str | None = Field(default=None, max_length=100)


class CameraUpdate(Strict):
    label: Annotated[str | None, NotNull] = Field(default=None, pattern=CAMERA_LABEL)
    make: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    serial: str | None = Field(default=None, max_length=100)


class CameraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str
    label: str
    make: str | None
    model: str | None
    serial: str | None
    version: int


class SkeletonFolderOut(BaseModel):
    profile: str
    storage_root: str
    root_relative_path: str = Field(description="Relative to the top of the storage root.")
    absolute_path: str | None = Field(
        description="On the calling workstation; null if it doesn't mount the root."
    )


class SkeletonCreated(BaseModel):
    created: list[str] = Field(description="`<root>:<path>` folders made just now.")
    existing: list[str]
    skipped_roots: list[str] = Field(description="Roots the server doesn't mount.")
