"""Asset types: list, add, edit, archive (dev-docs/02 asset_types)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import build, record_version, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import AssetType
from wah_server.schemas.assets import AssetTypeCreate, AssetTypeUpdate
from wah_server.services import asset_types
from wah_server.services.common import get_by_uuid

router = APIRouter(prefix="/asset-types")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
CREATE_FIELDS = ["key", "label", "description"]
EDIT_FIELDS = ["label", "description", "version"]


def _blank_to_none(fields: dict[str, Any], name: str) -> None:
    if fields.get(name) == "":
        fields[name] = None


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        rows = asset_types.list_asset_types(db, include_archived=True)
    full = {"asset_types": rows, "values": {}, **(context or {})}
    return render(request, "asset_types.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        asset_type = get_by_uuid(db, AssetType, uuid)
    defaults = {
        "label": asset_type.label,
        "description": asset_type.description or "",
        "version": str(asset_type.version),
    }
    full = {"asset_type": asset_type, "values": defaults, **context}
    return render(request, "asset_type_edit.html", me, full, status)


@router.get("")
def list_asset_types(request: Request, me: Manager) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_asset_type(request: Request, post: ManagerPost) -> HTMLResponse:
    fields: dict[str, Any] = values(post.form, CREATE_FIELDS)
    _blank_to_none(fields, "description")
    try:
        data = build(AssetTypeCreate, fields)
        with transaction(write=True) as db:
            created = asset_types.create_asset_type(db, post.user.actor, data)
    except AppError as error:
        return _list_page(request, post.user, {"error": error, "values": fields}, error.status)
    return _list_page(request, post.user, {"notice": f"Added {created.key}."})


@router.get("/{uuid}")
def edit_asset_type(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_asset_type(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    fields: dict[str, Any] = values(post.form, EDIT_FIELDS)
    _blank_to_none(fields, "description")
    try:
        version = record_version(fields.pop("version"))
        data = build(AssetTypeUpdate, fields)
        with transaction(write=True) as db:
            asset_types.update_asset_type(db, post.user.actor, uuid, data, version)
    except AppError as error:
        context = {"error": error, "values": {**fields, "version": text(post.form, "version")}}
        return _edit_page(request, post.user, uuid, context, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/archive")
def archive_asset_type(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            asset_types.archive_asset_type(db, post.user.actor, uuid, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Archived."})
