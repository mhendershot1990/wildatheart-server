"""Saving the automatic tags, which are on the Tags page (dev-docs/03)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.match_forms import BLANK_ROW, ROW_ADDED, check_rows, read_tag_rows
from wah_server.admin_ui.pages_asset_types import list_page
from wah_server.admin_ui.rendering import build, record_version, text
from wah_server.admin_ui.session import UiPost, form
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models.config_bodies.workflows import AutomaticTag
from wah_server.schemas.app_settings import AutomaticTagsIn
from wah_server.services import automatic_tags

router = APIRouter(prefix="/asset-types/automatic")
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]


@router.post("")
def save(request: Request, post: ManagerPost) -> HTMLResponse:
    typed: dict[str, Any] = {"version": text(post.form, "version")}
    try:
        typed["rows"] = read_tag_rows(post.form, "tag")
        if text(post.form, "add"):
            typed["rows"].append(BLANK_ROW)
            context = {**typed, "notice": ROW_ADDED, "added": "tag"}
            return list_page(request, post.user, context)
        check_rows(AutomaticTag, "Automatic asset types", typed["rows"])
        version = record_version(typed["version"])
        rows = build(AutomaticTagsIn, {"rows": typed["rows"]}).rows
        with transaction(write=True) as db:
            automatic_tags.set_automatic_tags(db, post.user.actor, rows, version)
    except AppError as error:
        return list_page(request, post.user, {"error": error, **typed}, error.status)
    return list_page(request, post.user, {"notice": "Saved."})
