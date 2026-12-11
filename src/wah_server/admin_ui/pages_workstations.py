"""Workstations: list, register, edit (optimistic locking)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import (
    build,
    checked,
    record_version,
    render,
    text,
    values,
)
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import Workstation, WorkstationOS
from wah_server.schemas.admin import WorkstationCreate, WorkstationUpdate
from wah_server.services import storage_roots, workstation_mounts, workstations
from wah_server.services.common import get_by_uuid

router = APIRouter(prefix="/workstations")
Admin = Annotated[UiUser, Depends(page("workstations.manage"))]
AdminPost = Annotated[UiPost, Depends(form("workstations.manage"))]
CREATE_FIELDS = ["hostname", "display_name", "os", "nas_mount_path"]
EDIT_FIELDS = ["display_name", "nas_mount_path", "version"]


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        rows = workstations.list_workstations(db)
    full = {"workstations": rows, "systems": list(WorkstationOS), "values": {}, **(context or {})}
    return render(request, "workstations.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        station = get_by_uuid(db, Workstation, uuid)
        roots = storage_roots.list_roots(db)
        mounts = {m.storage_root.key: m.mount_path for m in station.mounts}
    defaults = {
        "display_name": station.display_name,
        "nas_mount_path": station.nas_mount_path,
        "is_render_node": station.is_render_node,
        "version": str(station.version),
    }
    full = {
        "workstation": station,
        "values": defaults,
        "roots": roots,
        "mounts": mounts,
        **context,
    }
    return render(request, "workstation_edit.html", me, full, status)


@router.get("")
def list_workstations(request: Request, me: Admin) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_workstation(request: Request, post: AdminPost) -> HTMLResponse:
    fields: dict[str, Any] = values(post.form, CREATE_FIELDS)
    fields["is_render_node"] = checked(post.form, "is_render_node")
    try:
        data = build(WorkstationCreate, fields)
        with transaction(write=True) as db:
            station = workstations.create_workstation(db, post.user.actor, data)
    except AppError as error:
        return _list_page(request, post.user, {"error": error, "values": fields}, error.status)
    return _list_page(request, post.user, {"notice": f"Registered {station.display_name}."})


@router.get("/{uuid}")
def edit_workstation(request: Request, uuid: str, me: Admin) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_workstation(request: Request, uuid: str, post: AdminPost) -> HTMLResponse:
    fields: dict[str, Any] = values(post.form, EDIT_FIELDS)
    fields["is_render_node"] = checked(post.form, "is_render_node")
    try:
        version = record_version(fields.pop("version"))
        data = build(WorkstationUpdate, fields)
        with transaction(write=True) as db:
            workstations.update_workstation(db, post.user.actor, uuid, data, version)
    except AppError as error:
        refill = {**fields, "version": text(post.form, "version")}
        context = {"error": error, "values": refill}
        return _edit_page(request, post.user, uuid, context, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/mounts/{root_key}")
def set_mount(request: Request, uuid: str, root_key: str, post: AdminPost) -> HTMLResponse:
    """Set where this workstation mounts a root; an empty path removes the mount."""
    path = text(post.form, "mount_path")
    try:
        with transaction(write=True) as db:
            if path:
                workstation_mounts.set_mount(db, post.user.actor, uuid, root_key, path)
            else:
                workstation_mounts.remove_mount(db, post.user.actor, uuid, root_key)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": f"Saved the {root_key} mount."})
