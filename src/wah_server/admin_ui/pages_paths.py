"""The paths people can choose for a type of thing (dev-docs/17 "Path presets")."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import build, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.schemas.catalog import PresetIn
from wah_server.services.catalog.copy_paths import readable
from wah_server.services.catalog.presets import (
    all_presets,
    can_have_presets,
    remove_preset,
    save_preset,
)
from wah_server.services.catalog.schema_store import find_schema

router = APIRouter(prefix="/paths")
ManagerPost = Annotated[UiPost, Depends(form("catalog.manage"))]


def _page(request: Request, me: UiUser, context: dict[str, Any], status: int = 200) -> HTMLResponse:
    with transaction(write=False) as db:
        schema = find_schema(db)
        presets = all_presets(db)
    types = [
        {
            "key": key,
            "label": rule.label,
            "standard": [readable(schema, key, path.folder or "") for path in schema.paths[key]],
            "presets": presets.get(key, {}),
        }
        for key, rule in (schema.types.items() if schema else ())
        if schema and can_have_presets(schema, key)
    ]
    return render(request, "paths.html", me, {"types": types, **context}, status)


@router.get("")
def show(request: Request, me: Annotated[UiUser, Depends(page("catalog.manage"))]) -> HTMLResponse:
    return _page(request, me, {})


@router.post("")
def save(request: Request, post: ManagerPost) -> HTMLResponse:
    typed = values(post.form, ["type", "name", "folder", "file", "replaces"])
    try:
        ask = build(PresetIn, {key: value or None for key, value in typed.items()})
        with transaction(write=True) as db:
            save_preset(db, post.user.actor, ask)
    except AppError as error:
        return _page(request, post.user, {"error": error, "retry": typed}, error.status)
    notice = "Saved. New files can use it; files already there stay where they are."
    return _page(request, post.user, {"notice": notice})


@router.post("/remove")
def remove(request: Request, post: ManagerPost) -> HTMLResponse:
    try:
        with transaction(write=True) as db:
            remove_preset(db, post.user.actor, text(post.form, "type"), text(post.form, "name"))
    except AppError as error:
        return _page(request, post.user, {"error": error}, error.status)
    return _page(
        request, post.user, {"notice": "Removed. Files already there stay where they are."}
    )
