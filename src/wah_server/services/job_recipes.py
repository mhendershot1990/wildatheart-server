"""Job recipes: named, ordered Resolve steps (dev-docs/10 Job recipes)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import JobRecipe
from wah_server.schemas.resolve_config import RecipeCreate, RecipeUpdate, RenderStep, Step
from wah_server.schemas.resolve_config import SyncAudioStep as SyncStep
from wah_server.services import audit
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.render_presets import get_active_preset

AUDITED_FIELDS = ["key", "label", "description", "steps", "archived_at"]


def list_recipes(db: Session, *, include_archived: bool = False) -> list[JobRecipe]:
    """Every recipe by key; archived ones only when asked for."""
    stmt = select(JobRecipe).order_by(JobRecipe.key)
    if not include_archived:
        stmt = stmt.where(JobRecipe.archived_at.is_(None))
    return list(db.scalars(stmt))


def get_active_recipe(db: Session, key: str) -> JobRecipe:
    """A recipe jobs may be sent with (404 unknown, 409 archived)."""
    recipe = db.scalar(select(JobRecipe).where(JobRecipe.key == key))
    if recipe is None:
        raise AppError(404, "unknown_recipe", f"No job recipe '{key}'.", {"key": key})
    if recipe.archived_at is not None:
        raise AppError(409, "recipe_archived", f"Job recipe '{key}' is archived.")
    return recipe


def create_recipe(db: Session, actor: Actor, data: RecipeCreate) -> JobRecipe:
    """Add a recipe; its key is permanent."""
    if db.scalar(select(JobRecipe.id).where(JobRecipe.key == data.key)) is not None:
        raise AppError(409, "recipe_key_taken", f"Job recipe '{data.key}' exists.")
    recipe = JobRecipe(
        key=data.key,
        label=data.label,
        description=data.description,
        steps=_checked_steps(db, data.steps),
    )
    db.add(recipe)
    db.flush()
    after = audit.snapshot(recipe, AUDITED_FIELDS)
    audit.record(db, actor, "job_recipe.create", recipe, audit.Change(after=after))
    return recipe


def update_recipe(
    db: Session, actor: Actor, uuid: str, data: RecipeUpdate, expected_version: int | None
) -> JobRecipe:
    """Edit a recipe. Jobs already sent keep the steps they were sent with."""
    recipe = get_by_uuid(db, JobRecipe, uuid)
    ensure_version(recipe, expected_version)
    before = audit.snapshot(recipe, AUDITED_FIELDS)
    changes = data.model_dump(exclude_unset=True, exclude={"steps"})
    if data.steps is not None:
        changes["steps"] = _checked_steps(db, data.steps)
    for field, value in changes.items():
        setattr(recipe, field, value)
    db.flush()
    change = audit.diff(before, audit.snapshot(recipe, AUDITED_FIELDS))
    audit.record(db, actor, "job_recipe.update", recipe, change)
    return recipe


def archive_recipe(db: Session, actor: Actor, uuid: str, expected_version: int | None) -> JobRecipe:
    """Stop new jobs using a recipe; jobs already sent run as they were sent."""
    recipe = get_by_uuid(db, JobRecipe, uuid)
    if recipe.archived_at is not None:
        return recipe
    ensure_version(recipe, expected_version)
    recipe.archived_at = utcnow()
    db.flush()
    audit.record(db, actor, "job_recipe.archive", recipe)
    return recipe


def _checked_steps(db: Session, steps: list[Step]) -> list[dict[str, Any]]:
    """Presets and the audio asset type must exist; stored as plain JSON."""
    for step in steps:
        if isinstance(step, RenderStep):
            get_active_preset(db, step.preset)
        if isinstance(step, SyncStep):
            get_active_type(db, step.audio_asset_type)
    return [step.model_dump(mode="json") for step in steps]
