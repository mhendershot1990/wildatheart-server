"""Groups of a choice field's options (e.g. program categories), on the field's page."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.pages_project_fields import edit_page
from wah_server.admin_ui.rendering import build, record_version, text, values
from wah_server.admin_ui.session import UiPost, form
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.schemas.project_fields import GroupCreate, GroupUpdate
from wah_server.services import project_field_groups

router = APIRouter(prefix="/project-fields/{field_uuid}/groups")
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]


def _group_fields(post: UiPost, names: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = values(post.form, names)
    for name in ("code", "sort_order"):
        if fields.get(name) == "":
            del fields[name]  # left empty: unchanged, or the default
    return fields


@router.post("")
def create_group(request: Request, field_uuid: str, post: ManagerPost) -> HTMLResponse:
    fields = _group_fields(post, ["code", "label", "sort_order"])
    try:
        data = build(GroupCreate, fields)
        with transaction(write=True) as db:
            group = project_field_groups.create_group(db, post.user.actor, field_uuid, data)
    except AppError as error:
        context = {"error": error, "group_values": fields}
        return edit_page(request, post.user, field_uuid, context, error.status)
    return edit_page(request, post.user, field_uuid, {"notice": f"Added {group.code}."})


@router.post("/{uuid}")
def update_group(request: Request, field_uuid: str, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        fields = _group_fields(post, ["code", "label", "sort_order", "version"])
        version = record_version(fields.pop("version"))
        data = build(GroupUpdate, fields)
        with transaction(write=True) as db:
            project_field_groups.update_group(db, post.user.actor, uuid, data, version)
    except AppError as error:
        return edit_page(request, post.user, field_uuid, {"error": error}, error.status)
    return edit_page(request, post.user, field_uuid, {"notice": "Saved."})


@router.post("/{uuid}/archive")
def archive_group(request: Request, field_uuid: str, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            project_field_groups.archive_group(db, post.user.actor, uuid, version)
    except AppError as error:
        return edit_page(request, post.user, field_uuid, {"error": error}, error.status)
    return edit_page(request, post.user, field_uuid, {"notice": "Archived."})
