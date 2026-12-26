"""A job's steps: the recipe's, with options filled in when the job is sent (dev-docs/10).

Jobs keep this copy, so editing a recipe or preset later never changes a queued job.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import JobRecipe, Project, ProjectDay, StepStatus, StepType
from wah_server.paths import UnsafePathError
from wah_server.services.project_variables import day_values, project_values
from wah_server.services.render_presets import get_active_preset
from wah_server.templates import fill


@dataclass(frozen=True)
class StepContext:
    project: Project
    day: ProjectDay
    resolve_project: str  # key
    audio_sources: str | None
    primary_recorder: str | None


def recipe_option(recipe: JobRecipe, step_type: StepType) -> dict[str, Any] | None:
    """The recipe's options for a step type, or None when it doesn't run that step."""
    return next((s for s in recipe.steps if s["type"] == step_type), None)


def job_steps(db: Session, recipe: JobRecipe, context: StepContext) -> list[dict[str, Any]]:
    """The recipe's steps for one day's job, each `pending`, with resolved options."""
    return [
        {
            "index": index,
            "type": step["type"],
            "status": StepStatus.PENDING.value,
            "options": _options(db, step, context),
            "message": None,
        }
        for index, step in enumerate(recipe.steps)
    ]


def day_variables(db: Session, project: Project, day: ProjectDay) -> dict[str, Any]:
    """Project and day variables; {date} is the shoot day's date when it has one."""
    values = {**project_values(db, project), **day_values(day)}
    values["date"] = (day.date or utcnow().date()).isoformat()
    return values


def _options(db: Session, step: dict[str, Any], context: StepContext) -> dict[str, Any]:
    options = {k: v for k, v in step.items() if k != "type"}
    kind = step["type"]
    if kind == StepType.OPEN_PROJECT:
        return {"resolve_project": context.resolve_project}
    if kind == StepType.SYNC_AUDIO:
        options["audio_sources"] = context.audio_sources
        options["primary_recorder"] = context.primary_recorder
    if kind == StepType.BUILD_TIMELINE:
        values = day_variables(db, context.project, context.day)
        options = {"name": _fill(options["name"], values), "bin": _fill(options["bin"], values)}
    if kind == StepType.RENDER:
        options.update(_preset(db, options["preset"]))
    return options


def _preset(db: Session, key: str) -> dict[str, Any]:
    preset = get_active_preset(db, key)
    return {
        "preset_uuid": preset.uuid,
        "resolve_preset_name": preset.resolve_preset_name,
        "preset_file_sha256": preset.preset_file_sha256,
        "asset_type": preset.asset_type_key,
        "path_profile": preset.path_profile,
        "link_as_proxy": preset.link_as_proxy,
    }


def _fill(template: str, values: dict[str, Any]) -> str:
    try:
        return fill(template, values)
    except UnsafePathError as error:
        raise AppError(422, "missing_variables", f"Timeline template: {error}") from error
