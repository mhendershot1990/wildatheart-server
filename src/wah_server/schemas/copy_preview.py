"""Copy-plan preview and missing values (dev-docs/04 copy-rules/preview)."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from wah_server.models.enums import OffloadLayout, PlanAction, PlanSource, PlanState
from wah_server.schemas.offloads import MAX_EXCLUDED, AsIsFolder, ManifestEntry
from wah_server.schemas.projects import RelativePath
from wah_server.schemas.rolls import ROLL_NAME
from wah_server.schemas.users import Strict

PREVIEW_LINES = 20_000
Source = Literal["roll", "camera", "shoot_day", "project_field", "other"]


class PlanPreviewRequest(Strict):
    """Either `lines` (a card's manifest, up to 20,000 files) or a registering `offload`
    whose manifest pages are uploaded. Values sent here override the offload's own."""

    offload: str | None = None
    lines: list[ManifestEntry] | None = Field(default=None, max_length=PREVIEW_LINES)
    layout: OffloadLayout | None = None
    as_is_folder: AsIsFolder = None
    roll_name: str | None = Field(default=None, pattern=ROLL_NAME)
    camera_uuid: str | None = None
    shoot_day_uuid: str | None = None
    exclude: list[RelativePath] | None = Field(default=None, max_length=MAX_EXCLUDED)
    profile_overrides: dict[RelativePath, str] | None = Field(
        default=None,
        max_length=MAX_EXCLUDED,
        description="Replaces the offload's overrides (see ProfileOverrides); {} clears them.",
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
    profiles: list[str]  # path profiles that need it
    field: str | None = None  # the project field's key, for source project_field
    options: list[VariableOption] | None = None  # null: free text, or edit the record


class PlanOverride(BaseModel):
    """What one `profile_overrides` entry did: the clips it governs and where they go."""

    path: str
    profile: str
    target_folder: str | None  # null: a value the profile needs is missing
    clip_count: int
    file_count: int
    bytes: int


class PlanFolder(BaseModel):
    action: PlanAction
    asset_type: str
    profile: str | None
    source: PlanSource  # who chose the profile: an override, a copy rule, or the default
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
    overrides: list[PlanOverride]  # entries that govern at least one clip, by path
    missing_variables: list[MissingVariable]
    conflicts: list[str]  # planned targets already used by another roll's files (max 20)
    ready: bool  # nothing missing and no conflicts: the commit would succeed
