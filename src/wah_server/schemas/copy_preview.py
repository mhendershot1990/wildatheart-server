"""Copy-plan preview and missing values (dev-docs/04 copy-plan/preview)."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from wah_server.models.enums import OffloadLayout, PlanAction, PlanSource, PlanState
from wah_server.schemas.offloads import MAX_EXCLUDED, AsIsFolder, ManifestEntry, Template
from wah_server.schemas.projects import RelativePath
from wah_server.schemas.rolls import ROLL_NAME
from wah_server.schemas.tags import Tags
from wah_server.schemas.users import Strict

PREVIEW_LINES = 20_000
Source = Literal["roll", "camera", "shoot_day", "lang", "project_field", "other"]


class PlanPreviewRequest(Strict):
    """Either `lines` (a card's manifest, up to 20,000 files) or a registering `offload`
    whose manifest pages are uploaded. Values sent here override the offload's own."""

    offload: str | None = None
    lines: list[ManifestEntry] | None = Field(default=None, max_length=PREVIEW_LINES)
    template: Template = None
    layout: OffloadLayout | None = None
    as_is_folder: AsIsFolder = None
    roll_name: str | None = Field(default=None, pattern=ROLL_NAME)
    camera_uuid: str | None = None
    shoot_day_uuid: str | None = None
    exclude: list[RelativePath] | None = Field(default=None, max_length=MAX_EXCLUDED)
    tags: Tags | None = Field(
        default=None, description="Replaces the offload's tags; {} clears them."
    )

    @model_validator(mode="after")
    def _one_manifest(self) -> PlanPreviewRequest:
        if (self.offload is None) == (self.lines is None):
            raise ValueError("send either offload or lines")
        return self


class VariableOption(BaseModel):
    value: str  # a camera / shoot day uuid, or a choice field's option value
    label: str


class MissingVariable(BaseModel):
    name: str  # the template variable, e.g. `session`, `program.category`
    label: str
    source: Source
    path_templates: list[str]  # path templates that need it
    paths: list[str]  # the tagged or source folders it is for; empty: the whole card
    field: str | None = None  # the project field's key, for source project_field
    options: list[VariableOption] | None = None  # null: free text, or edit the record


class PlanTag(BaseModel):
    """What one tagged path covers (a longer tagged path inside it counts its own files)."""

    path: str
    target_folders: list[str]
    file_count: int
    bytes: int


class FolderNeeded(BaseModel):
    """An asset type with no folder of its own, or several: set `folder` on the tags."""

    asset_type: str
    path_templates: list[str]  # to choose from
    paths: list[str]  # the tagged or source folders it is for


class PlanFolder(BaseModel):
    action: PlanAction
    asset_type: str | None  # null: untagged
    path_template: str | None
    source: PlanSource | None  # what gave the asset type; null: untagged
    target_folder: str | None  # null: not copied, or a value it needs is missing
    file_count: int
    bytes: int


class PlanPreview(BaseModel):
    layout: OffloadLayout
    roll_name: str | None
    card_format: str
    clip_count: int
    file_count: int
    bytes: int
    files_by_plan_state: dict[PlanState, int]
    folders: list[PlanFolder]
    tags: list[PlanTag]  # tagged paths that cover something, by path
    untagged: list[str]  # files, or whole folders, that need a tag or have to be skipped
    folders_needed: list[FolderNeeded]
    missing_variables: list[MissingVariable]
    conflicts: list[str]  # targets another file of the plan or project has too (max 20)
    ready: bool  # none of the four above: the commit would succeed
