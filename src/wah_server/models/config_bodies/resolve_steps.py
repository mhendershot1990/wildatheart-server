"""The steps DaVinci Resolve runs: in a workflow, or picked by hand (dev-docs/10 Steps).

The step types are a fixed vocabulary; which steps run, and their options, is data.
"""

from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from wah_server.models.config_bodies.base import KEY, PATH_TEMPLATE_KEY, Body, Template
from wah_server.models.config_bodies.matching import ClipMatch, Match, whole_clips
from wah_server.models.resolve_enums import AudioFrom, AudioSources, RenderPer, StepType, SyncMode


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
    match: ClipMatch = None


class SyncAudioStep(Body):
    """The audio it syncs is always imported, whatever the import step matches."""

    type: Literal["sync_audio"]
    match: Annotated[Match, AfterValidator(whole_clips), Field(description="The audio.")]
    audio_from: AudioFrom = AudioFrom.SELECTION
    mode: SyncMode = SyncMode.TIMECODE
    channel: Literal["auto", "mix"] | Annotated[int, Field(ge=1, le=64)] = "auto"
    retain_embedded_audio: bool = False
    retain_video_metadata: bool = False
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
    match: ClipMatch = None
    preset: str = Field(pattern=KEY, description="Render preset key.")
    path_template: str = Field(pattern=PATH_TEMPLATE_KEY, description="Where the output goes.")
    asset_type: str = Field(pattern=KEY, description="The output's tag.")
    per: RenderPer = RenderPer.CLIP
    link_as_proxy: bool = False

    @model_validator(mode="after")
    def _timeline_is_whole(self) -> RenderStep:
        if self.per is RenderPer.TIMELINE and (self.match or self.link_as_proxy):
            raise ValueError("a timeline render takes no match and can't be linked as a proxy")
        return self


ResolveStep = OpenProjectStep | ImportStep | SyncAudioStep | BuildTimelineStep | RenderStep
ONCE = (StepType.OPEN_PROJECT, StepType.IMPORT, StepType.SYNC_AUDIO, StepType.BUILD_TIMELINE)


def check_order(steps: list[ResolveStep]) -> list[ResolveStep]:
    """open_project first; everything after it works on imported clips."""
    if not steps:
        return steps
    if steps[0].type != StepType.OPEN_PROJECT:
        raise ValueError("the Resolve steps start with open_project")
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


def _add_needed(steps: list[ResolveStep]) -> list[ResolveStep]:
    """One step can be run alone: opening the project and importing are added."""
    types = [step.type for step in steps]
    opening = [] if StepType.OPEN_PROJECT in types else [OpenProjectStep(type="open_project")]
    steps = [*opening, *steps]
    if StepType.IMPORT not in types and len(steps) > 1:
        steps.insert(1, ImportStep(type="import"))
    return steps


StepsByHand = Annotated[
    list[Annotated[ResolveStep, Field(discriminator="type")]],
    Field(min_length=1, max_length=20),
    AfterValidator(_add_needed),
    AfterValidator(check_order),
]
