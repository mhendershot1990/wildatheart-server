"""Automatic tags: the studio's list of match → tag, run on every offload (dev-docs/03)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.match_forms import (
    CLIP_ROLES,
    INDEX_ROLE,
    SIDECAR_ROLE,
    check_rows,
    match_choices,
    read_tag_rows,
)
from wah_server.admin_ui.rendering import build, record_version, render, text
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models.config_bodies.workflows import AutomaticTag
from wah_server.schemas.app_settings import AutomaticTagsIn
from wah_server.services import automatic_tags

router = APIRouter(prefix="/automatic-tags")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
ROLES = {**CLIP_ROLES, **SIDECAR_ROLE, **INDEX_ROLE}


def _page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        saved = automatic_tags.describe_automatic_tags(db)
        choices = match_choices(db)
    full = {
        "rows": [row.model_dump(mode="json") for row in saved.rows],
        "version": saved.version,
        "choices": choices,
        "roles": ROLES,
        **(context or {}),
    }
    return render(request, "automatic_tags.html", me, full, status)


@router.get("")
def show(request: Request, me: Manager) -> HTMLResponse:
    return _page(request, me)


@router.post("")
def save(request: Request, post: ManagerPost) -> HTMLResponse:
    typed: dict[str, Any] = {"version": text(post.form, "version")}
    try:
        typed["rows"] = read_tag_rows(post.form, "tag")
        check_rows(AutomaticTag, "Automatic tags", typed["rows"])
        version = record_version(typed["version"])
        rows = build(AutomaticTagsIn, {"rows": typed["rows"]}).rows
        with transaction(write=True) as db:
            automatic_tags.set_automatic_tags(db, post.user.actor, rows, version)
    except AppError as error:
        return _page(request, post.user, {"error": error, **typed}, error.status)
    return _page(request, post.user, {"notice": "Saved."})
