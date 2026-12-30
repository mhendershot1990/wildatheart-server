"""Copy-plan preview and missing values (dev-docs/04 copy-plan/preview)."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from wah_server.models.config_bodies.workflows import CopyRows, PathTemplateKeys
from wah_server.models.enums import PlanAction, PlanSource, PlanState
from wah_server.schemas.offloads import MAX_EXCLUDED, ManifestEntry
from wah_server.schemas.projects import RelativePath
from wah_server.schemas.rolls import ROLL_NAME
from wah_server.schemas.tags import Tags
from wah_server.schemas.users import Strict

PREVIEW_LINES = 20_000
Source = Literal["roll", "camera", "shoot_day", "lang", "project_field", "other"]


class PreviewJob(Strict):
    """A copy job as far as the plan needs it."""

    workflow: str | None = Field(default=None, description="Null: the files placed by hand.")
    drive_paths: PathTemplateKeys = Field(
        default_factory=list, description="The path templates picked for its shuttle drives."
    )


class PlanPreviewRequest(Strict):
    """Either `lines` (a card's manifest, up to 20,000 files) or an `offload` whose manifest
    pages are uploaded; a registered one is previewed for the files no job has taken yet.
    Values sent here override the offload's own."""

    offload: str | None = None
    lines: list[ManifestEntry] | None = Field(default=None, max_length=PREVIEW_LINES)
    jobs: list[PreviewJob] | None = Field(
        default=None,
        max_length=20,
        description="Replaces the offload's. Files placed by hand are planned either way.",
    )
    copy_rows: CopyRows | None = Field(default=None, description="Replaces the offload's.")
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
    target_folders: list[str]  # `<location>/<folder>`
    file_count: int
    bytes: int


class PlanJob(BaseModel):
    """What one copy job would copy or leave in place."""

    workflow: str | None  # null: placed by hand
    file_count: int
    bytes: int


class Waiting(BaseModel):
    """Files no copy job takes: tag and place them, skip them, or do it in a later job."""

    asset_type: str | None  # null: untagged
    paths: list[str]  # files, or whole folders


class Clash(BaseModel):
    """Files several workflows want: set `workflows` on their tags to pick one, or several if
    they copy to different places."""

    workflows: list[str]
    paths: list[str]


class Unplaced(BaseModel):
    """Tagged files without a path: pick one, leave them in place or skip them."""

    asset_type: str
    paths: list[str]  # the tagged or source folders it is for


class PlanFolder(BaseModel):
    """Files that go to one folder. A file with several places counts in each."""

    action: PlanAction
    asset_type: str | None  # null: untagged
    path_template: str | None
    workflow: str | None  # null: by hand, or no job
    source: PlanSource | None  # what gave the asset type; null: untagged
    location: str | None  # its label; null: not copied, or `on_drive`
    on_drive: bool  # on the shuttle drives that have this path template
    # From the top of the location or drive; null: not copied, or a value it needs is missing.
    target_folder: str | None
    file_count: int
    bytes: int


class PlanFiles(BaseModel):
    """Files with the same tag, action and paths."""

    action: PlanAction
    asset_type: str | None  # null: untagged
    path_templates: list[str]  # where they go on locations
    file_count: int
    paths: list[str]  # files, or whole folders; empty for a source of more than 20,000 files


class PlanPreview(BaseModel):
    roll_name: str | None
    card_format: str
    clip_count: int
    file_count: int
    bytes: int
    files_by_plan_state: dict[PlanState, int]
    jobs: list[PlanJob]
    folders: list[PlanFolder]
    tags: list[PlanTag]  # tagged paths that cover something, by path
    files: list[PlanFiles]  # every file once
    untagged: list[str]  # files, or whole folders, a job takes but nothing tags
    waiting: list[Waiting]  # doesn't stop the other files
    clashes: list[Clash]
    unplaced: list[Unplaced]
    missing_variables: list[MissingVariable]
    conflicts: list[str]  # `<location>/<path>` that another file has too (max 20)
    # Locations the calling workstation doesn't mount: a job that copies to them can't start.
    unmounted: list[str]
    ready: bool  # some job has files, and only `waiting` is not empty
