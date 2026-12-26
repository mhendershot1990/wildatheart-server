"""Checking that what a workflow's steps name exists (dev-docs/03 Workflows)."""

from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import PathTemplate, PathType
from wah_server.models.config_bodies.matching import Match
from wah_server.models.config_bodies.resolve_steps import ImportStep, RenderStep, SyncAudioStep
from wah_server.models.config_bodies.workflows import CopyStep, Step, TagStep
from wah_server.services.asset_types import get_active_type
from wah_server.services.render_presets import get_active_preset


def ensure_known(db: Session, filter_: Match | None, steps: Sequence[Step]) -> None:
    """The tags, path templates and render presets the steps name must exist."""
    tags = {match.asset_type for match in (filter_, *_matches(steps)) if match}
    tags |= {row.asset_type for step in steps if isinstance(step, TagStep) for row in step.rows}
    renders = [step for step in steps if isinstance(step, RenderStep)]
    for key in sorted(filter(None, tags | {render.asset_type for render in renders})):
        get_active_type(db, key)
    for key in sorted({render.preset for render in renders}):
        get_active_preset(db, key)
    copies = [row for step in steps if isinstance(step, CopyStep) for row in step.rows]
    _ensure_paths(db, {row.path_template for row in copies}, PathType.COPY)
    _ensure_paths(db, {render.path_template for render in renders}, PathType.RENDER)


def _matches(steps: Sequence[Step]) -> Iterable[Match | None]:
    for step in steps:
        if isinstance(step, TagStep | CopyStep):
            yield from (row.match for row in step.rows)
        elif isinstance(step, ImportStep | SyncAudioStep | RenderStep):
            yield step.match


def _ensure_paths(db: Session, keys: Iterable[str | None], wanted: PathType) -> None:
    """One key has one type everywhere, so any row with it will do."""
    for key in sorted(filter(None, keys)):
        found = db.scalar(select(PathTemplate).where(PathTemplate.key == key).limit(1))
        if found is None:
            raise AppError(
                404, "unknown_path_template", f"No path template '{key}'.", {"path_template": key}
            )
        if found.type is not wanted:
            message = f"'{key}' must be a path template of type {wanted}."
            raise AppError(422, "wrong_path_type", message)
