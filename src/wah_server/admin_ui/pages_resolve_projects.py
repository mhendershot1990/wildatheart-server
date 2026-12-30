"""Resolve project references, per project: list, add, edit, archive (dev-docs/10)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import build, checked, record_version, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import ProjectStatus, ResolveProject
from wah_server.models.config_bodies import ResolveProjectBody
from wah_server.schemas.resolve_projects import ResolveProjectCreate, ResolveProjectUpdate
from wah_server.services import projects, resolve_projects
from wah_server.services.common import PageRequest, get_by_uuid
from wah_server.services.new_keys import free_resolve_project_key

router = APIRouter(prefix="/resolve-projects")
Manager = Annotated[UiUser, Depends(page("projects.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("projects.manage"))]
StudioPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
TEXT_FIELDS = [
    "label",
    "kind",
    "project_name",
    "db_type",
    "db_name",
    "db_ip",
    "folder_path",
    "cloud_media_template",
    "cloud_sync_mode",
]
FLAGS = ["is_main", "create_if_missing", "cloud_is_collab"]
OPTIONAL = {"db_type", "db_name", "db_ip", "folder_path", "cloud_media_template"}


def _submitted(post: UiPost, names: list[str]) -> dict[str, Any]:
    """Text fields (blank optional ones as null) and ticked checkboxes."""
    fields: dict[str, Any] = values(post.form, names)
    for name in OPTIONAL & fields.keys():
        fields[name] = fields[name] or None
    if not fields.get("cloud_sync_mode"):
        fields.pop("cloud_sync_mode", None)  # the default, `none`
    fields.update({flag: checked(post.form, flag) for flag in FLAGS})
    return fields


def _shown(source: ResolveProject | ResolveProjectBody, version: int) -> dict[str, Any]:
    """A saved Resolve project as form values."""
    shown: dict[str, Any] = {name: getattr(source, name) or "" for name in TEXT_FIELDS}
    shown.update({flag: getattr(source, flag) for flag in FLAGS})
    return {**shown, "version": str(version)}


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        rows = resolve_projects.list_all(db)
        default = _shown(*resolve_projects.describe_default(db))
        active, _ = projects.list_projects(db, ProjectStatus.ACTIVE, PageRequest(limit=500))
    full = {"references": rows, "projects": active, "default": default}
    full["values"] = {**default, "label": "", "is_main": False}
    full.update(context or {})
    return render(request, "resolve_projects.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        reference = get_by_uuid(db, ResolveProject, uuid)
    full = {"reference": reference, "values": _shown(reference, reference.version), **context}
    return render(request, "resolve_project_edit.html", me, full, status)


@router.get("")
def list_references(request: Request, me: Manager) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_reference(request: Request, post: ManagerPost) -> HTMLResponse:
    fields = _submitted(post, TEXT_FIELDS)
    project_uuid = text(post.form, "project")
    try:
        with transaction(write=True) as db:
            key = free_resolve_project_key(db, project_uuid, fields["label"])
            data = build(ResolveProjectCreate, {**fields, "key": key})
            created = resolve_projects.create_reference(db, post.user.actor, project_uuid, data)
    except AppError as error:
        return _list_page(
            request,
            post.user,
            {"error": error, "adding": True, "values": {**fields, "project": project_uuid}},
            error.status,
        )
    return _list_page(request, post.user, {"notice": f"Added {created.label}."})


@router.post("/default")
def save_default(request: Request, post: StudioPost) -> HTMLResponse:
    fields = _submitted(post, [n for n in TEXT_FIELDS if n != "label"])
    fields.update(label="Main", is_main=True)
    submitted = text(post.form, "version")
    try:
        version = record_version(submitted)
        body = build(ResolveProjectBody, fields)
        with transaction(write=True) as db:
            resolve_projects.set_default(db, post.user.actor, body, version or None)
    except AppError as error:
        typed = {"default": {**fields, "version": submitted}, "editing_default": True}
        return _list_page(request, post.user, {"error": error, **typed}, error.status)
    return _list_page(request, post.user, {"notice": "Saved. New Resolve projects use this."})


@router.get("/{uuid}")
def edit_reference(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_reference(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    fields = _submitted(post, [n for n in TEXT_FIELDS if n != "kind"])
    try:
        version = record_version(text(post.form, "version"))
        data = build(ResolveProjectUpdate, fields)
        with transaction(write=True) as db:
            resolve_projects.update_reference(db, post.user.actor, uuid, data, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/archive")
def archive_reference(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            resolve_projects.archive_reference(db, post.user.actor, uuid, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Archived."})
