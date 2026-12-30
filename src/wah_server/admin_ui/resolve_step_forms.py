"""The Resolve steps of a workflow: their choices, and reading them from a form."""

from typing import Any

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from wah_server.admin_ui.match_forms import Row, read_match, row_number
from wah_server.admin_ui.rendering import checked, text
from wah_server.errors import AppError
from wah_server.models.config_bodies.resolve_steps import (
    BuildTimelineStep,
    ImportStep,
    OpenProjectStep,
    RenderStep,
    ResolveStep,
    SyncAudioStep,
)
from wah_server.models.resolve_enums import AudioFrom, AudioSources, RenderPer, StepType, SyncMode
from wah_server.services import render_presets

STEP_NAMES = {
    StepType.OPEN_PROJECT: "Open project",
    StepType.IMPORT: "Import",
    StepType.SYNC_AUDIO: "Sync audio",
    StepType.BUILD_TIMELINE: "Build timeline",
    StepType.RENDER: "Render",
}
MODELS = {
    StepType.OPEN_PROJECT: OpenProjectStep,
    StepType.IMPORT: ImportStep,
    StepType.SYNC_AUDIO: SyncAudioStep,
    StepType.BUILD_TIMELINE: BuildTimelineStep,
    StepType.RENDER: RenderStep,
}
MISSING = {
    "path template": "output path",
    "asset type": "output asset type",
    "preset": "render preset",
}
TICK_BOXES = ("retain_embedded_audio", "retain_video_metadata", "link_as_proxy")
AUDIO_FROM = {
    AudioFrom.SELECTION: "The clips selected",
    AudioFrom.SAME_DAY: "Every card of the same shoot day",
    AudioFrom.SAME_ROLL: "The cards the selected clips are from",
}
AUDIO_SOURCES = {AudioSources.ALL: "All recorders", AudioSources.PRIMARY: "One chosen recorder"}
SYNC_MODES = {SyncMode.TIMECODE: "Timecode", SyncMode.WAVEFORM: "Waveform"}
RENDER_PER = {RenderPer.CLIP: "Each clip", RenderPer.TIMELINE: "The day's timeline"}


def step_choices(db: Session) -> dict[str, Any]:
    """What the steps' drop-down lists offer: value → what the user reads."""
    presets = render_presets.list_presets(db)
    return {
        "names": STEP_NAMES,
        "audio_from": AUDIO_FROM,
        "audio_sources": AUDIO_SOURCES,
        "modes": SYNC_MODES,
        "per": RENDER_PER,
        "presets": {p.key: p.label for p in presets},
    }


def read_steps(form: FormData) -> list[Row]:
    """The steps by number, without the ones ticked for removal."""
    steps: list[tuple[float, Row]] = []
    i = 0
    while f"step-{i}-order" in form:
        name = f"step-{i}"
        if not checked(form, f"{name}-remove"):
            steps.append((row_number(text(form, f"{name}-order")), _read_step(form, name)))
        i += 1
    return [step for _, step in sorted(steps, key=lambda numbered: numbered[0])]


def blank_step(kind: str) -> Row:
    """A new step with its defaults filled in."""
    fields = MODELS[_known(kind)].model_fields.items()
    defaults = {name: f.default for name, f in fields if not f.is_required()}
    return {"type": kind, **defaults}


def check_steps(steps: list[Row]) -> None:
    """422 naming the first wrong step by its number on the page."""
    for number, step in enumerate(steps, start=1):
        try:
            TypeAdapter[ResolveStep](MODELS[step["type"]]).validate_python(step)
        except ValidationError as error:
            where = f"Resolve step {number}, {STEP_NAMES[step['type']]}"
            raise AppError(422, "validation_failed", f"{where}: {_reason(error)}.") from error


def _known(kind: str) -> StepType:
    try:
        return StepType(kind)
    except ValueError:
        raise AppError(422, "validation_failed", f"There is no step '{kind}'.") from None


def _read_step(form: FormData, name: str) -> Row:
    """Fields left empty are left out, so their defaults apply."""
    kind = _known(text(form, f"{name}-type"))
    step: Row = {"type": kind.value}
    for field in MODELS[kind].model_fields.keys() - {"type"}:
        if field == "match":
            value: Any = read_match(form, name)
        elif field in TICK_BOXES:
            value = checked(form, f"{name}-{field}")
        else:
            value = text(form, f"{name}-{field}")
        if value not in ("", {}):
            step[field] = value
    return step


def _reason(error: ValidationError) -> str:
    first = error.errors()[0]
    field = str(first["loc"][0]).replace("_", " ") if first["loc"] else ""
    if first["type"] == "missing":
        return (
            "say which audio to sync"
            if field == "match"
            else f"choose the {MISSING.get(field, field)}"
        )
    reason = first["msg"].removeprefix("Value error, ")
    return f"{field}: {reason}" if field else reason
