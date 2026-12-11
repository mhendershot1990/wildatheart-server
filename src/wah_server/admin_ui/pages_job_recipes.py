"""Job recipes: list, add, edit, archive. Steps are edited as YAML (dev-docs/10)."""

from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import build, record_version, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import JobRecipe
from wah_server.schemas.resolve_config import RecipeCreate, RecipeUpdate
from wah_server.services import job_recipes
from wah_server.services.common import get_by_uuid

router = APIRouter(prefix="/job-recipes")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
EXAMPLE_STEPS = """- type: open_project
- type: import
- type: render
  preset: proxy
"""


def steps_yaml(steps: list[dict[str, Any]]) -> str:
    return yaml.safe_dump(steps, sort_keys=False, allow_unicode=True)


def _parsed_fields(post: UiPost, names: list[str]) -> dict[str, Any]:
    """The submitted fields, with the steps YAML parsed (422 if it isn't YAML)."""
    fields: dict[str, Any] = values(post.form, names)
    fields["description"] = fields["description"] or None
    try:
        fields["steps"] = yaml.safe_load(text(post.form, "steps", strip=False)) or []
    except yaml.YAMLError as error:
        raise AppError(422, "invalid_yaml", f"Steps aren't valid YAML: {error}") from error
    return fields


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        rows = job_recipes.list_recipes(db, include_archived=True)
    full = {"recipes": rows, "values": {"steps": EXAMPLE_STEPS}, **(context or {})}
    return render(request, "job_recipes.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        recipe = get_by_uuid(db, JobRecipe, uuid)
    defaults = {
        "label": recipe.label,
        "description": recipe.description or "",
        "steps": steps_yaml(recipe.steps),
        "version": str(recipe.version),
    }
    full = {"recipe": recipe, "values": defaults, **context}
    return render(request, "job_recipe_edit.html", me, full, status)


@router.get("")
def list_recipes(request: Request, me: Manager) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_recipe(request: Request, post: ManagerPost) -> HTMLResponse:
    submitted = values(post.form, ["key", "label", "description"])
    submitted["steps"] = text(post.form, "steps", strip=False)
    try:
        data = build(RecipeCreate, _parsed_fields(post, ["key", "label", "description"]))
        with transaction(write=True) as db:
            created = job_recipes.create_recipe(db, post.user.actor, data)
    except AppError as error:
        context = {"error": error, "values": submitted}
        return _list_page(request, post.user, context, error.status)
    return _list_page(request, post.user, {"notice": f"Added {created.key}."})


@router.get("/{uuid}")
def edit_recipe(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_recipe(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        data = build(RecipeUpdate, _parsed_fields(post, ["label", "description"]))
        with transaction(write=True) as db:
            job_recipes.update_recipe(db, post.user.actor, uuid, data, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/archive")
def archive_recipe(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            job_recipes.archive_recipe(db, post.user.actor, uuid, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Archived."})
