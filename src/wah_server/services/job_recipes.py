"""Job recipes: named, ordered Resolve steps (dev-docs/10 Job recipes)."""

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import JobRecipe
from wah_server.models.config_bodies.resolve import RenderStep, Step
from wah_server.models.config_bodies.resolve import SyncAudioStep as SyncStep
from wah_server.schemas.resolve_config import RecipeCreate, RecipeUpdate
from wah_server.services import audit, config_store
from wah_server.services.asset_types import get_active_type
from wah_server.services.common import ensure_version, get_by_uuid
from wah_server.services.render_presets import get_active_preset

AUDITED_FIELDS = ["key", "label", "description", "steps", "archived_at"]


def list_recipes(db: Session, *, include_archived: bool = False) -> list[JobRecipe]:
    """Every recipe by key; archived ones only when asked for."""
    return config_store.rows(db, JobRecipe, archived=include_archived)


def get_active_recipe(db: Session, key: str) -> JobRecipe:
    """A recipe jobs may be sent with (404 unknown, 409 archived)."""
    recipe = config_store.find(db, JobRecipe, key)
    if recipe is None:
        raise AppError(404, "unknown_recipe", f"No job recipe '{key}'.", {"key": key})
    if recipe.archived_at is not None:
        raise AppError(409, "recipe_archived", f"Job recipe '{key}' is archived.")
    return recipe


def create_recipe(db: Session, actor: Actor, data: RecipeCreate) -> JobRecipe:
    """Add a recipe; its key is permanent."""
    if config_store.find(db, JobRecipe, data.key) is not None:
        raise AppError(409, "recipe_key_taken", f"Job recipe '{data.key}' exists.")
    _check_steps(db, data.steps)
    recipe = config_store.add(db, JobRecipe, data.key, data.model_dump(exclude={"key"}))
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
    _check_steps(db, data.steps or [])
    config_store.change(db, recipe, data.model_dump(exclude_unset=True))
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


def _check_steps(db: Session, steps: list[Step]) -> None:
    """The presets and audio asset type the steps name must exist."""
    for step in steps:
        if isinstance(step, RenderStep):
            get_active_preset(db, step.preset)
        if isinstance(step, SyncStep):
            get_active_type(db, step.audio_asset_type)
