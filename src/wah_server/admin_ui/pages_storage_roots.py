"""Storage roots: list, add, edit, archive (dev-docs/02 storage_roots)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import build, record_version, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import StorageRoot
from wah_server.schemas.storage import StorageRootCreate, StorageRootUpdate
from wah_server.services import storage_roots
from wah_server.services.common import get_by_uuid
from wah_server.services.new_keys import free_key

router = APIRouter(prefix="/storage-roots")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
CREATE_FIELDS = ["label", "description"]
EDIT_FIELDS = ["label", "description", "version"]


def _blank_to_none(fields: dict[str, Any], name: str) -> None:
    if fields.get(name) == "":
        fields[name] = None


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        rows = storage_roots.list_roots(db, include_archived=True)
    full = {"roots": rows, "values": {}, **(context or {})}
    return render(request, "storage_roots.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        root = get_by_uuid(db, StorageRoot, uuid)
    defaults = {
        "label": root.label,
        "description": root.description or "",
        "version": str(root.version),
    }
    full = {"root": root, "values": defaults, **context}
    return render(request, "storage_root_edit.html", me, full, status)


@router.get("")
def list_roots(request: Request, me: Manager) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_root(request: Request, post: ManagerPost) -> HTMLResponse:
    fields: dict[str, Any] = values(post.form, CREATE_FIELDS)
    _blank_to_none(fields, "description")
    try:
        with transaction(write=True) as db:
            key = free_key(db, StorageRoot, fields["label"])
            data = build(StorageRootCreate, {**fields, "key": key})
            created = storage_roots.create_root(db, post.user.actor, data)
    except AppError as error:
        return _list_page(request, post.user, {"error": error, "values": fields}, error.status)
    return _list_page(request, post.user, {"notice": f"Added {created.label}."})


@router.get("/{uuid}")
def edit_root(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_root(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    fields: dict[str, Any] = values(post.form, EDIT_FIELDS)
    _blank_to_none(fields, "description")
    try:
        version = record_version(fields.pop("version"))
        data = build(StorageRootUpdate, fields)
        with transaction(write=True) as db:
            storage_roots.update_root(db, post.user.actor, uuid, data, version)
    except AppError as error:
        context = {"error": error, "values": {**fields, "version": text(post.form, "version")}}
        return _edit_page(request, post.user, uuid, context, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/archive")
def archive_root(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            storage_roots.archive_root(db, post.user.actor, uuid, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Archived."})
