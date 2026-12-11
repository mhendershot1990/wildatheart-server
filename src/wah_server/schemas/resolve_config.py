"""Render presets and job recipes (global), Resolve project references (per project).

The step types are a fixed vocabulary; which steps a recipe runs, and their options, is
data (dev-docs/10 Job recipes).
"""

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from wah_server.models.resolve_enums import (
    AudioMatch,
    AudioSources,
    RenderPer,
    StepType,
    SyncMode,
)
from wah_server.paths import UnsafePathError
from wah_server.schemas.assets import ASSET_TYPE_KEY, PROFILE_KEY
from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict
from wah_server.templates import template_fields

KEY = r"^[a-z0-9_]{2,32}$"
Label = Annotated[str, Field(min_length=1, max_length=100)]


def _template(value: str) -> str:
    try:
        template_fields(value)
    except UnsafePathError as error:
        raise ValueError(str(error)) from error
    return value


Template = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_template)]


class OpenProjectStep(Strict):
    type: Literal["open_project"]
    resolve_project: str | None = Field(
        default=None,
        pattern=KEY,
        description="Resolve project key; null: the one chosen when sending (else the main).",
    )


class ImportStep(Strict):
    """Bins mirror the clips' folders under the project root; imported clips are reused."""

    type: Literal["import"]


class SyncAudioStep(Strict):
    type: Literal["sync_audio"]
    audio_asset_type: str = Field(
        pattern=ASSET_TYPE_KEY, description="Audio comes from clips of this asset type."
    )
    mode: SyncMode = SyncMode.TIMECODE
    channel: Literal["auto", "mix"] | Annotated[int, Field(ge=1, le=64)] = "auto"
    retain_embedded_audio: bool = False
    retain_video_metadata: bool = False
    audio_match: AudioMatch = AudioMatch.SAME_DAY
    audio_sources: AudioSources = Field(
        default=AudioSources.ALL, description="Default; the sender may change it."
    )


class BuildTimelineStep(Strict):
    """One timeline per shoot day, laid out by timecode. A rebuild makes a new version."""

    type: Literal["build_timeline"]
    name: Template = "{session}_{date}"
    bin: Template = "Timelines/{session}"


class RenderStep(Strict):
    type: Literal["render"]
    preset: str = Field(pattern=KEY, description="Render preset key.")
    per: RenderPer = RenderPer.CLIP


Step = Annotated[
    OpenProjectStep | ImportStep | SyncAudioStep | BuildTimelineStep | RenderStep,
    Field(discriminator="type"),
]
ONCE = (StepType.OPEN_PROJECT, StepType.IMPORT, StepType.SYNC_AUDIO, StepType.BUILD_TIMELINE)


def _check_order(steps: list[Step]) -> list[Step]:
    """open_project first; everything after it works on imported clips."""
    if not steps or steps[0].type != StepType.OPEN_PROJECT:
        raise ValueError("a recipe starts with open_project")
    types = [step.type for step in steps]
    for once in ONCE:
        if types.count(once) > 1:
            raise ValueError(f"{once} may appear only once")
    for index, step in enumerate(steps[1:], start=1):
        earlier = types[:index]
        if step.type != StepType.IMPORT and StepType.IMPORT not in earlier:
            raise ValueError(f"{step.type} needs an import step before it")
        timeline_render = isinstance(step, RenderStep) and step.per is RenderPer.TIMELINE
        if timeline_render and StepType.BUILD_TIMELINE not in earlier:
            raise ValueError("render per timeline needs a build_timeline step before it")
    return steps


Steps = Annotated[list[Step], Field(max_length=20), AfterValidator(_check_order)]


class RecipeCreate(Strict):
    key: str = Field(pattern=KEY)
    label: Label
    description: str | None = Field(default=None, max_length=1000)
    steps: Steps


class RecipeUpdate(Strict):
    label: Annotated[Label | None, NotNull] = None
    description: str | None = Field(default=None, max_length=1000)
    steps: Annotated[Steps | None, NotNull] = None


class RecipeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    key: str
    label: str
    description: str | None
    steps: list[dict[str, Any]]
    archived_at: dt.datetime | None
    version: int


class PresetCreate(Strict):
    key: str = Field(pattern=KEY)
    label: Label
    resolve_preset_name: str = Field(min_length=1, max_length=200)
    asset_type: str = Field(pattern=ASSET_TYPE_KEY, description="What the output is.")
    path_profile: str = Field(pattern=PROFILE_KEY, description="Where the output goes.")
    link_as_proxy: bool = False


class PresetUpdate(Strict):
    label: Annotated[Label | None, NotNull] = None
    resolve_preset_name: Annotated[str | None, NotNull] = Field(
        default=None, min_length=1, max_length=200
    )
    asset_type: Annotated[str | None, NotNull] = Field(default=None, pattern=ASSET_TYPE_KEY)
    path_profile: Annotated[str | None, NotNull] = Field(default=None, pattern=PROFILE_KEY)
    link_as_proxy: Annotated[bool | None, NotNull] = None


class PresetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    key: str
    label: str
    resolve_preset_name: str
    asset_type_key: str
    path_profile: str
    link_as_proxy: bool
    preset_file_name: str | None
    preset_file_sha256: str | None
    archived_at: dt.datetime | None
    version: int
