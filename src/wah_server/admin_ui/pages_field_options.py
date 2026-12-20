"""Options of a choice project field, managed on the field's page (dev-docs/02)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.pages_project_fields import edit_page
from wah_server.admin_ui.rendering import build, record_version, text, values
from wah_server.admin_ui.session import UiPost, form
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.schemas.project_fields import OptionCreate, OptionUpdate
from wah_server.services import project_field_options

router = APIRouter(prefix="/project-fields/{field_uuid}/options")
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]


def parse_attributes(raw: str) -> dict[str, str]:
    """`category=02_PODCASTS; region=EU` (or one per line) → a dict; 422 if malformed."""
    attributes: dict[str, str] = {}
    for item in raw.replace("\n", ";").split(";"):
        if not item.strip():
            continue
        key, sep, value = item.partition("=")
        if not sep:
            raise AppError(422, "validation_failed", f"Attribute '{item.strip()}' needs key=value.")
        attributes[key.strip()] = value.strip()
    return attributes


def _option_fields(post: UiPost, names: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = values(post.form, names)
    fields["attributes"] = parse_attributes(text(post.form, "attributes", strip=False))
    fields["group"] = text(post.form, "group") or None
    for name in ("value", "sort_order"):
        if fields.get(name) == "":
            del fields[name]  # left empty: unchanged, or the default
    return fields


@router.post("")
def create_option(request: Request, field_uuid: str, post: ManagerPost) -> HTMLResponse:
    refill = values(post.form, ["value", "label", "sort_order", "attributes", "group"])
    try:
        data = build(OptionCreate, _option_fields(post, ["value", "label", "sort_order"]))
        with transaction(write=True) as db:
            option = project_field_options.create_option(db, post.user.actor, field_uuid, data)
    except AppError as error:
        context = {"error": error, "option_values": refill}
        return edit_page(request, post.user, field_uuid, context, error.status)
    return edit_page(request, post.user, field_uuid, {"notice": f"Added {option.value}."})


@router.post("/{uuid}")
def update_option(request: Request, field_uuid: str, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        fields = _option_fields(post, ["value", "label", "sort_order", "version"])
        version = record_version(fields.pop("version"))
        data = build(OptionUpdate, fields)
        with transaction(write=True) as db:
            project_field_options.update_option(db, post.user.actor, uuid, data, version)
    except AppError as error:
        return edit_page(request, post.user, field_uuid, {"error": error}, error.status)
    return edit_page(request, post.user, field_uuid, {"notice": "Saved the option."})


@router.post("/{uuid}/archive")
def archive_option(request: Request, field_uuid: str, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            project_field_options.archive_option(db, post.user.actor, uuid, version)
    except AppError as error:
        return edit_page(request, post.user, field_uuid, {"error": error}, error.status)
    return edit_page(request, post.user, field_uuid, {"notice": "Archived the option."})
