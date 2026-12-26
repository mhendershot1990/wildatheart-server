"""The job spec: what the server sends a worker for one Resolve job (one shoot day).

Field names follow dev-docs/10-resolve-jobs.md (resolve_projects, render_presets, steps).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, cast

type Json = dict[str, Any]
STEP_TYPES = ("open_project", "import", "sync_audio", "build_timeline", "render")


class SpecError(ValueError):
    """The job spec is malformed."""


@dataclass(frozen=True)
class ResolveProjectRef:
    kind: Literal["local", "cloud"]
    project_name: str
    create_if_missing: bool = False
    db_type: str = "Disk"
    db_name: str | None = None
    db_ip: str | None = None
    folder_path: str = ""
    cloud_media_path: str = ""
    cloud_sync_mode: Literal["none", "proxy_only", "proxy_and_orig"] = "none"
    cloud_is_collab: bool = False


@dataclass(frozen=True)
class Clip:
    id: str
    path: str
    folder: str
    camera: str
    roll: str = ""
    timecode: str | None = None
    fps: str | None = None
    duration_frames: int | None = None


@dataclass(frozen=True)
class AudioClip:
    id: str
    path: str
    folder: str
    recorder: str
    timecode: str | None = None
    fps: str | None = None
    duration_frames: int | None = None
    sync: bool = True  # False: imported, but neither synced nor placed on the timeline


@dataclass(frozen=True)
class Step:
    type: str
    options: Json = field(default_factory=lambda: {})


@dataclass(frozen=True)
class RenderPreset:
    key: str
    resolve_preset_name: str
    preset_file: str | None = None
    force_import: bool = False


@dataclass(frozen=True)
class RenderOutputs:
    clips: dict[str, str] = field(default_factory=lambda: {})
    timeline: str | None = None


@dataclass(frozen=True)
class Job:
    id: str
    project_code: str
    project_root: str
    session: str
    date: str
    resolve_project: ResolveProjectRef
    steps: tuple[Step, ...]
    clips: tuple[Clip, ...] = ()
    audio_clips: tuple[AudioClip, ...] = ()
    audio_sources: Literal["all", "primary"] = "all"
    primary_recorder: str | None = None
    render_presets: dict[str, RenderPreset] = field(default_factory=lambda: {})
    outputs: dict[str, RenderOutputs] = field(default_factory=lambda: {})


def _build[T](cls: type[T], data: Any, what: str) -> T:
    if not isinstance(data, dict):
        raise SpecError(f"{what} must be an object")
    try:
        return cls(**data)
    except TypeError as exc:
        raise SpecError(f"{what}: {exc}") from exc


def _items(data: Json, key: str) -> list[Any]:
    value = data.get(key, [])
    if not isinstance(value, list):
        raise SpecError(f"{key} must be a list")
    return list(cast(list[Any], value))


def _mapping(data: Json, key: str) -> dict[str, Any]:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise SpecError(f"{key} must be an object")
    return dict(cast(dict[str, Any], value))


def _steps(data: Json) -> tuple[Step, ...]:
    steps = tuple(_build(Step, s, "step") for s in _items(data, "steps"))
    for step in steps:
        if step.type not in STEP_TYPES:
            raise SpecError(f"unknown step type {step.type!r}")
    return steps


def _presets(data: Json) -> dict[str, RenderPreset]:
    raw = _mapping(data, "render_presets")
    return {key: _build(RenderPreset, {"key": key, **value}, key) for key, value in raw.items()}


def _outputs(data: Json) -> dict[str, RenderOutputs]:
    raw = _mapping(data, "outputs")
    return {key: _build(RenderOutputs, value, f"outputs.{key}") for key, value in raw.items()}


def parse_job(data: Json) -> Job:
    """Build a Job from the JSON the server (or a job.json file) provides."""
    fields = {
        key: value
        for key, value in data.items()
        if key not in {"steps", "resolve_project", "clips", "audio_clips"}
        and key not in {"render_presets", "outputs"}
    }
    job = _build(
        Job,
        {
            **fields,
            "resolve_project": _build(
                ResolveProjectRef, data.get("resolve_project"), "resolve_project"
            ),
            "steps": _steps(data),
            "clips": tuple(_build(Clip, c, "clip") for c in _items(data, "clips")),
            "audio_clips": tuple(
                _build(AudioClip, a, "audio clip") for a in _items(data, "audio_clips")
            ),
            "render_presets": _presets(data),
            "outputs": _outputs(data),
        },
        "job",
    )
    _check_primary(job)
    return job


def _check_primary(job: Job) -> None:
    if job.audio_sources == "primary" and not job.primary_recorder:
        raise SpecError("audio_sources 'primary' needs primary_recorder")


def option[T](options: Json, key: str, default: T) -> T:
    """Read a step option, checking it has the default's type."""
    value = options.get(key, default)
    if default is not None and not isinstance(value, type(default)):
        raise SpecError(f"option {key!r} must be {type(default).__name__}")
    return value


def check_options(step: str, options: Json, allowed: set[str]) -> None:
    unknown = set(options) - allowed
    if unknown:
        raise SpecError(f"{step}: unknown options {sorted(unknown)}")
