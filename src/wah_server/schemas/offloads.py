"""Request/response models for offload registration and plans (dev-docs/04 Offloads)."""

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wah_server.models.enums import (
    DestinationState,
    OffloadLayout,
    OffloadStatus,
    PlanAction,
    PlanState,
)
from wah_server.schemas.common import NotNull
from wah_server.schemas.projects import RelativePath
from wah_server.schemas.rolls import ROLL_NAME
from wah_server.schemas.users import Strict

PAGE_LINES = 2000
MAX_EXCLUDED = 10_000
AbsolutePath = Annotated[str, Field(min_length=1, max_length=1000, pattern=r"^/")]


class DestinationRequest(Strict):
    label: str = Field(min_length=1, max_length=100)
    kind: Literal["nas", "shuttle"]
    volume_path: AbsolutePath | None = Field(
        default=None, description="Shuttle drives: the mounted volume on this workstation."
    )

    @model_validator(mode="after")
    def _shuttle_needs_a_volume(self) -> DestinationRequest:
        if self.kind == "shuttle" and self.volume_path is None:
            raise ValueError("a shuttle destination needs volume_path")
        return self


Excluded = Annotated[
    list[RelativePath],
    Field(
        default_factory=list,
        max_length=MAX_EXCLUDED,
        description="Card-relative files or folders not to copy. A clip with any excluded "
        "file is skipped whole; the files stay registered as not_planned.",
    ),
]
ProfileOverrides = Annotated[
    dict[RelativePath, str],
    Field(
        default_factory=dict,
        max_length=MAX_EXCLUDED,
        description="Card-relative file or folder → path profile key, for this offload only. "
        "A clip with any covered file goes to that profile instead of the copy rules' choice "
        "(the longest covering path wins; exclusions still win). rules layout only.",
    ),
]
AsIsFolder = Annotated[
    RelativePath | None,
    Field(description="as_is only: a folder under the project root. Default: the root itself."),
]


class OffloadStart(Strict):
    project: str
    roll_name: str | None = Field(
        default=None,
        pattern=ROLL_NAME,
        description="Required for layout=rules. as_is: default from volume_name, else the "
        "source folder's name, made unique in the project.",
    )
    layout: OffloadLayout = OffloadLayout.RULES
    as_is_folder: AsIsFolder = None
    exclude: Excluded
    profile_overrides: ProfileOverrides
    camera_uuid: str | None = None
    shoot_day_uuid: str | None = None
    source_root: AbsolutePath
    volume_name: str | None = Field(default=None, max_length=255)
    volume_uuid: str | None = Field(default=None, max_length=64)
    destinations: list[DestinationRequest] = Field(min_length=1, max_length=8)
    file_count: int = Field(ge=0)
    bytes: int = Field(ge=0)
    reoffload: bool = False

    @model_validator(mode="after")
    def _layout_fields(self) -> OffloadStart:
        if self.layout is OffloadLayout.RULES and self.roll_name is None:
            raise ValueError("a rules layout needs roll_name")
        if self.layout is OffloadLayout.RULES and self.as_is_folder is not None:
            raise ValueError("as_is_folder needs layout as_is")
        return self


class OffloadUpdate(Strict):
    """Fill in what the plan needs before commit; only the keys sent change (null clears)."""

    roll_name: Annotated[str | None, NotNull] = Field(default=None, pattern=ROLL_NAME)
    camera_uuid: str | None = None
    shoot_day_uuid: str | None = None
    layout: Annotated[OffloadLayout | None, NotNull] = None
    as_is_folder: AsIsFolder = None
    exclude: Annotated[list[RelativePath] | None, NotNull] = Field(
        default=None, max_length=MAX_EXCLUDED
    )
    profile_overrides: Annotated[dict[RelativePath, str] | None, NotNull] = Field(
        default=None, max_length=MAX_EXCLUDED
    )


class ManifestEntry(BaseModel):
    """One `wah-manifest/1` file line; extra keys (kind, clip hint) are ignored."""

    path: RelativePath
    size: int = Field(ge=0)
    mtime: str | None = Field(default=None, max_length=40)


class ManifestPage(Strict):
    page: int = Field(ge=1)
    lines: list[ManifestEntry] = Field(max_length=PAGE_LINES)


class ManifestCommit(Strict):
    pages: int = Field(ge=0)
    file_count: int = Field(ge=0)
    bytes: int = Field(ge=0)


class DestinationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    label: str
    destination_path: str
    absolute_destination_path: str
    attempt: int
    state: DestinationState | None
    copy_destination_id: str | None


class OffloadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str
    roll_uuid: str = Field(validation_alias="uuid", description="The offload's own uuid.")
    roll_name: str = Field(validation_alias="name")
    camera_uuid: str | None
    shoot_day_uuid: str | None
    status: OffloadStatus
    layout: OffloadLayout
    as_is_folder: str | None
    exclude: list[str] = Field(validation_alias="excluded_paths")
    profile_overrides: dict[str, str]
    source_root: str
    is_reoffload: bool
    expected_file_count: int
    expected_bytes: int
    planned_file_count: int
    planned_bytes: int
    copy_job_id: str | None
    started_at: dt.datetime | None
    completed_at: dt.datetime | None
    created_at: dt.datetime
    destinations: list[DestinationOut]


class CommitOut(BaseModel):
    offload: OffloadOut
    card_format: str
    clip_count: int
    files_by_plan_state: dict[PlanState, int]
    plan_pages: int


class PlanLine(BaseModel):
    path: str
    clip: str | None
    action: PlanAction
    asset_type: str
    target_folder: str | None
    target: str | None  # target_folder + "/" + path: wah-copyd's PlanStore reads this one


class PlanPage(BaseModel):
    page: int
    pages: int
    lines: list[PlanLine]
