"""Import sections for render presets and job recipes (dev-docs/03 Import)."""

from typing import Any

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import JobRecipe, RenderPreset
from wah_server.schemas.resolve_config import PresetUpdate, RecipeUpdate
from wah_server.services import job_recipes, render_presets
from wah_server.services.pipeline_config.keyed import Section


def preset_section(db: Session, actor: Actor) -> Section:
    """Render presets by key. A preset file is uploaded separately and isn't in the file."""
    rows = {p.key: p for p in render_presets.list_presets(db, include_archived=True)}
    return Section(
        entity="render_preset",
        rows=rows,
        editable=["label", "resolve_preset_name", "asset_type", "path_template", "link_as_proxy"],
        create=lambda item: render_presets.create_preset(db, actor, item),
        update=lambda row, diff: render_presets.update_preset(
            db, actor, row.uuid, PresetUpdate(**diff), None
        ),
        archive=lambda row: render_presets.archive_preset(db, actor, row.uuid, None),
    )


def recipe_section(db: Session, actor: Actor) -> Section:
    """Job recipes by key; steps are compared as a whole."""
    rows = {r.key: r for r in job_recipes.list_recipes(db, include_archived=True)}
    return Section(
        entity="job_recipe",
        rows=rows,
        editable=["label", "description", "steps"],
        create=lambda item: job_recipes.create_recipe(db, actor, item),
        update=lambda row, diff: job_recipes.update_recipe(
            db, actor, row.uuid, RecipeUpdate(**diff), None
        ),
        archive=lambda row: job_recipes.archive_recipe(db, actor, row.uuid, None),
    )


def export_preset(row: RenderPreset) -> Any:
    return {
        "key": row.key,
        "label": row.label,
        "resolve_preset_name": row.resolve_preset_name,
        "asset_type": row.asset_type_key,
        "path_template": row.path_template,
        "link_as_proxy": row.link_as_proxy,
    }


def export_recipe(row: JobRecipe) -> Any:
    return {
        "key": row.key,
        "label": row.label,
        "description": row.description,
        "steps": row.steps,
    }
