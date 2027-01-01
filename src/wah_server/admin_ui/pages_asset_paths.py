"""Paths people make for what is in a program or project (dev-docs/17 "Path presets")."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.pages_assets import asset_page
from wah_server.admin_ui.rendering import build, text, values
from wah_server.admin_ui.session import UiPost, form
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.schemas.catalog import PresetIn
from wah_server.services.catalog import presets

router = APIRouter(prefix="/assets/{uuid}/paths")
ManagerPost = Annotated[UiPost, Depends(form("catalog.manage"))]


@router.post("")
def save(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    typed = values(post.form, ["type", "name", "folder", "file", "replaces"])
    try:
        ask = build(PresetIn, {key: value or None for key, value in typed.items()})
        with transaction(write=True) as db:
            presets.save_preset(db, post.user.actor, uuid, ask)
    except AppError as error:
        context = {"error": error, "path_retry": typed}
        return asset_page(request, post.user, uuid, context, error.status)
    notice = "Saved. New files can use it; files already there stay where they are."
    return asset_page(request, post.user, uuid, {"notice": notice})


@router.post("/remove")
def remove(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    type_key, name = text(post.form, "type"), text(post.form, "name")
    try:
        with transaction(write=True) as db:
            presets.remove_preset(db, post.user.actor, uuid, type_key, name)
    except AppError as error:
        return asset_page(request, post.user, uuid, {"error": error}, error.status)
    notice = "Removed. Files already there stay where they are."
    return asset_page(request, post.user, uuid, {"notice": notice})
