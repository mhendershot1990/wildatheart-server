"""Project fields: list, add, edit, archive (dev-docs/02 config).

Options of choice fields are on the field's page (pages_field_options.py).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import build, checked, record_version, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import FieldType, ProjectField
from wah_server.schemas.project_fields import ProjectFieldCreate, ProjectFieldUpdate
from wah_server.services import project_fields
from wah_server.services.common import get_by_uuid
from wah_server.services.new_keys import free_key

router = APIRouter(prefix="/project-fields")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
CREATE_FIELDS = ["label", "field_type", "pattern", "sort_order"]
EDIT_FIELDS = ["key", "label", "pattern", "sort_order", "group_key", "group_label", "version"]


def _from_form(post: UiPost, names: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = values(post.form, names)
    fields["required"] = checked(post.form, "required")
    if fields.get("pattern") == "":
        fields["pattern"] = None
    for name in ("key", "sort_order", "group_key", "group_label"):
        if fields.get(name) == "":
            del fields[name]  # left empty: the default, or unchanged
    return fields


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        rows = project_fields.list_fields(db, include_archived=True)
    defaults = {"sort_order": "0", "field_type": FieldType.TEXT.value}
    full = {"fields": rows, "types": list(FieldType), "values": defaults, **(context or {})}
    return render(request, "project_fields.html", me, full, status)


def edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    """The field's page: its settings and, for a choice field, its options."""
    with transaction(write=False) as db:
        field = get_by_uuid(db, ProjectField, uuid)
    defaults = {
        "key": field.key,
        "label": field.label,
        "required": field.required,
        "pattern": field.pattern or "",
        "sort_order": str(field.sort_order),
        "group_key": field.group_key or "",
        "group_label": field.group_label or "",
        "version": str(field.version),
    }
    full = {"field": field, "values": defaults, "option_values": {}, "group_values": {}, **context}
    return render(request, "project_field_edit.html", me, full, status)


@router.get("")
def list_fields(request: Request, me: Manager) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_field(request: Request, post: ManagerPost) -> HTMLResponse:
    fields = _from_form(post, CREATE_FIELDS)
    try:
        with transaction(write=True) as db:
            key = free_key(db, ProjectField, fields["label"])
            data = build(ProjectFieldCreate, {**fields, "key": key})
            created = project_fields.create_field(db, post.user.actor, data)
    except AppError as error:
        return _list_page(request, post.user, {"error": error, "values": fields}, error.status)
    return _list_page(request, post.user, {"notice": f"Added {created.label}."})


@router.get("/{uuid}")
def edit_field(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_field(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    fields = _from_form(post, EDIT_FIELDS)
    try:
        version = record_version(fields.pop("version"))
        data = build(ProjectFieldUpdate, fields)
        with transaction(write=True) as db:
            project_fields.update_field(db, post.user.actor, uuid, data, version)
    except AppError as error:
        context = {"error": error, "values": {**fields, "version": text(post.form, "version")}}
        return edit_page(request, post.user, uuid, context, error.status)
    return edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/archive")
def archive_field(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            project_fields.archive_field(db, post.user.actor, uuid, version)
    except AppError as error:
        return edit_page(request, post.user, uuid, {"error": error}, error.status)
    return edit_page(request, post.user, uuid, {"notice": "Archived."})
