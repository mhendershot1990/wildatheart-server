"""A job's steps, with options filled in when the job is sent (dev-docs/10).

Jobs keep this copy, so editing a workflow or preset later never changes a queued job.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import Project, ProjectDay, StepStatus
from wah_server.models.config_bodies.resolve_steps import (
    BuildTimelineStep,
    OpenProjectStep,
    RenderStep,
    ResolveStep,
    SyncAudioStep,
)
from wah_server.paths import UnsafePathError
from wah_server.services.project_variables import day_values, project_values, today
from wah_server.services.render_presets import get_active_preset
from wah_server.templates import fill


@dataclass(frozen=True)
class StepContext:
    project: Project
    day: ProjectDay
    resolve_project: str  # key
    audio_sources: str | None
    primary_recorder: str | None


def find_step[S: ResolveStep](steps: Sequence[ResolveStep], wanted: type[S]) -> S | None:
    """The first step of a type, or None when it isn't run."""
    return next((step for step in steps if isinstance(step, wanted)), None)


def job_steps(
    db: Session, steps: Sequence[ResolveStep], context: StepContext
) -> list[dict[str, Any]]:
    """The steps for one day's job, each `pending`, with resolved options."""
    return [
        {
            "index": index,
            "type": step.type,
            "status": StepStatus.PENDING.value,
            "options": step.model_dump(mode="json", exclude={"type"}) | _filled(db, step, context),
            "message": None,
        }
        for index, step in enumerate(steps)
    ]


def day_variables(db: Session, project: Project, day: ProjectDay) -> dict[str, Any]:
    """Project and day variables, and today's {date}."""
    return {**project_values(db, project), **day_values(day), "date": today()}


def _filled(db: Session, step: ResolveStep, context: StepContext) -> dict[str, Any]:
    """The options that are only known now."""
    if isinstance(step, OpenProjectStep):
        return {"resolve_project": context.resolve_project}
    if isinstance(step, SyncAudioStep):
        return {
            "audio_sources": context.audio_sources,
            "primary_recorder": context.primary_recorder,
        }
    if isinstance(step, BuildTimelineStep):
        values = day_variables(db, context.project, context.day)
        return {"name": _fill(step.name, values), "bin": _fill(step.bin, values)}
    if isinstance(step, RenderStep):
        return _preset(db, step.preset)
    return {}


def _preset(db: Session, key: str) -> dict[str, Any]:
    preset = get_active_preset(db, key)
    return {
        "preset_uuid": preset.uuid,
        "resolve_preset_name": preset.resolve_preset_name,
        "preset_file_sha256": preset.preset_file_sha256,
    }


def _fill(template: str, values: dict[str, Any]) -> str:
    try:
        return fill(template, values)
    except UnsafePathError as error:
        raise AppError(422, "missing_variables", f"Timeline template: {error}") from error
