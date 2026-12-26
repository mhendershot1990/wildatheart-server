"""Render presets: list, add, edit, upload the preset file, archive (dev-docs/10)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from starlette.datastructures import UploadFile

from wah_server.admin_ui.rendering import build, checked, record_version, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import PathType, RenderPreset
from wah_server.schemas.resolve_config import PresetCreate, PresetUpdate
from wah_server.services import asset_types, path_templates, render_presets
from wah_server.services.common import get_by_uuid

router = APIRouter(prefix="/render-presets")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
TEXT_FIELDS = ["label", "resolve_preset_name", "asset_type", "path_template"]


def _choices() -> dict[str, Any]:
    with transaction(write=False) as db:
        return {
            "asset_types": [t.key for t in asset_types.list_asset_types(db)],
            "path_templates": [
                p.key
                for p in path_templates.list_studio_path_templates(db)
                if p.type is PathType.RENDER
            ],
        }


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        rows = render_presets.list_presets(db, include_archived=True)
    full = {"presets": rows, "values": {}, **_choices(), **(context or {})}
    return render(request, "render_presets.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        preset = get_by_uuid(db, RenderPreset, uuid)
    defaults = {
        "label": preset.label,
        "resolve_preset_name": preset.resolve_preset_name,
        "asset_type": preset.asset_type_key,
        "path_template": preset.path_template,
        "link_as_proxy": preset.link_as_proxy,
        "version": str(preset.version),
    }
    full = {"preset": preset, "values": defaults, **_choices(), **context}
    return render(request, "render_preset_edit.html", me, full, status)


@router.get("")
def list_presets(request: Request, me: Manager) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_preset(request: Request, post: ManagerPost) -> HTMLResponse:
    fields: dict[str, Any] = values(post.form, ["key", *TEXT_FIELDS])
    fields["link_as_proxy"] = checked(post.form, "link_as_proxy")
    try:
        data = build(PresetCreate, fields)
        with transaction(write=True) as db:
            created = render_presets.create_preset(db, post.user.actor, data)
    except AppError as error:
        return _list_page(request, post.user, {"error": error, "values": fields}, error.status)
    return _list_page(request, post.user, {"notice": f"Added {created.key}."})


@router.get("/{uuid}")
def edit_preset(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_preset(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    fields: dict[str, Any] = values(post.form, TEXT_FIELDS)
    fields["link_as_proxy"] = checked(post.form, "link_as_proxy")
    try:
        version = record_version(text(post.form, "version"))
        data = build(PresetUpdate, fields)
        with transaction(write=True) as db:
            render_presets.update_preset(db, post.user.actor, uuid, data, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/file")
def upload_file(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    upload = post.form.get("preset_file")
    try:
        if not isinstance(upload, UploadFile) or not upload.filename:
            raise AppError(422, "invalid_preset_file", "Choose the exported preset file.")
        content = upload.file.read(render_presets.MAX_PRESET_FILE_BYTES + 1)
        with transaction(write=True) as db:
            render_presets.set_preset_file(db, post.user.actor, uuid, upload.filename, content)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Preset file stored."})


@router.post("/{uuid}/archive")
def archive_preset(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            render_presets.archive_preset(db, post.user.actor, uuid, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Archived."})
