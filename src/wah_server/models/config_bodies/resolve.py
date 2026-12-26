"""Bodies of Resolve setup: render presets, job recipes, Resolve project references.

The step types are a fixed vocabulary; which steps a recipe runs, and their options, is
data (dev-docs/10 Job recipes).
"""

from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from wah_server.models.config_bodies.base import KEY, PATH_TEMPLATE_KEY, Body, Label
from wah_server.models.resolve_enums import (
    AudioMatch,
    AudioSources,
    CloudSyncMode,
    RenderPer,
    ResolveDbType,
    ResolveProjectKind,
    StepType,
    SyncMode,
)
from wah_server.paths import UnsafePathError
from wah_server.templates import template_fields

DEFAULT_RESOLVE_PROJECT_NAME = "{project_code}_{title}"


def _template(value: str) -> str:
    try:
        template_fields(value)
    except UnsafePathError as error:
        raise ValueError(str(error)) from error
    return value


Template = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_template)]


class OpenProjectStep(Body):
    type: Literal["open_project"]
    resolve_project: str | None = Field(
        default=None,
        pattern=KEY,
        description="Resolve project key; null: the one chosen when sending (else the main).",
    )


class ImportStep(Body):
    """Bins mirror the clips' folders under the project root; imported clips are reused."""

    type: Literal["import"]


class SyncAudioStep(Body):
    type: Literal["sync_audio"]
    audio_asset_type: str = Field(
        pattern=KEY, description="Audio comes from clips of this asset type."
    )
    mode: SyncMode = SyncMode.TIMECODE
    channel: Literal["auto", "mix"] | Annotated[int, Field(ge=1, le=64)] = "auto"
    retain_embedded_audio: bool = False
    retain_video_metadata: bool = False
    audio_match: AudioMatch = AudioMatch.SAME_DAY
    audio_sources: AudioSources = Field(
        default=AudioSources.ALL, description="Default; the sender may change it."
    )


class BuildTimelineStep(Body):
    """One timeline per shoot day, laid out by timecode. A rebuild makes a new version."""

    type: Literal["build_timeline"]
    name: Template = "{session}_{day_date}"
    bin: Template = "Timelines/{session}"


class RenderStep(Body):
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


class JobRecipeBody(Body):
    label: Label
    description: str | None = Field(default=None, max_length=1000)
    steps: Steps


class RenderPresetFields(Body):
    label: Label
    resolve_preset_name: str = Field(min_length=1, max_length=200)
    asset_type: str = Field(pattern=KEY, description="What the output is.")
    path_template: str = Field(pattern=PATH_TEMPLATE_KEY, description="Where the output goes.")
    link_as_proxy: bool = False


class RenderPresetBody(RenderPresetFields):
    """With the exported preset (.xml, as base64), so workers can import it when theirs is
    missing or differs. Small, and in the database so backups include it."""

    preset_file: str | None = None
    preset_file_name: str | None = Field(default=None, max_length=200)
    preset_file_sha256: str | None = Field(default=None, max_length=64)


LOCAL_ONLY = ("db_type", "db_name", "db_ip", "folder_path")


class ResolveProjectBody(Body):
    """Everything but the key; checked as a whole on create and after every update."""

    label: Label
    kind: ResolveProjectKind
    is_main: bool = False
    project_name: Template = Field(
        default=DEFAULT_RESOLVE_PROJECT_NAME,
        description="Resolve project name: a template over the project's variables.",
    )
    create_if_missing: bool = True
    db_type: ResolveDbType | None = Field(default=None, description="Local only.")
    db_name: str | None = Field(default=None, min_length=1, max_length=100)
    db_ip: str | None = Field(default=None, min_length=1, max_length=100)
    folder_path: str | None = Field(
        default=None, min_length=1, max_length=500, description="Project manager folder."
    )
    cloud_media_template: str | None = Field(
        default=None,
        pattern=PATH_TEMPLATE_KEY,
        description="Cloud only: path template whose folder is the media path on each worker.",
    )
    cloud_sync_mode: CloudSyncMode = CloudSyncMode.NONE
    cloud_is_collab: bool = False

    @model_validator(mode="after")
    def _kind_fields(self) -> ResolveProjectBody:
        if self.kind is ResolveProjectKind.LOCAL:
            _check_local(self)
        else:
            _check_cloud(self)
        return self


def _check_local(fields: ResolveProjectBody) -> None:
    if fields.db_type is None or fields.db_name is None:
        raise ValueError("a local Resolve project needs db_type and db_name")
    if fields.db_type is ResolveDbType.POSTGRESQL and fields.db_ip is None:
        raise ValueError("a PostgreSQL project library needs db_ip")
    if fields.cloud_media_template is not None:
        raise ValueError("cloud_media_template is for cloud projects only")


def _check_cloud(fields: ResolveProjectBody) -> None:
    if fields.cloud_media_template is None:
        raise ValueError("a cloud Resolve project needs cloud_media_template")
    local = [name for name in LOCAL_ONLY if getattr(fields, name) is not None]
    if local:
        raise ValueError(f"{', '.join(local)}: local projects only")
