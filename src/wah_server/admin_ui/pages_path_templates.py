"""Studio-wide path templates: list, add, edit, archive (dev-docs/02 config)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import build, checked, record_version, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import PRIMARY_ROOT, PathTemplate, PathType
from wah_server.schemas.assets import PathTemplateCreate, PathTemplateUpdate
from wah_server.services import asset_types, path_templates, storage_roots
from wah_server.services.common import get_by_uuid
from wah_server.services.path_preview import (
    Samples,
    TemplateDraft,
    load_samples,
    preview_path_template,
)
from wah_server.services.path_tokens import token_groups
from wah_server.services.project_root import describe_project_folder, set_project_folder

router = APIRouter(prefix="/path-templates")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
TEMPLATE_FIELDS = ["label", "folder", "file_name", "storage_root"]
CREATE_FIELDS = ["key", "type", "asset_type", *TEMPLATE_FIELDS]
PREVIEW_ONLY = "Preview only: nothing was saved."


def _clean(fields: dict[str, Any]) -> dict[str, Any]:
    """An empty file name or asset type means "none"."""
    return {
        name: None if name in {"file_name", "asset_type"} and value == "" else value
        for name, value in fields.items()
    }


def _choices() -> dict[str, Any]:
    with transaction(write=False) as db:
        types = asset_types.list_asset_types(db)
        roots = storage_roots.list_roots(db)
        tokens = token_groups(db)
        samples = load_samples(db)
    return {
        "asset_types": types,
        "roots": roots,
        "types": list(PathType),
        "token_groups": tokens,
        "samples": samples,
    }


def _draft(kind: str, fields: dict[str, Any]) -> TemplateDraft:
    """A form's values (saved, typed or partly missing) as something to preview."""
    return TemplateDraft(
        type=kind,
        folder=fields.get("folder") or "",
        file_name=fields.get("file_name") or "",
        storage_root=fields.get("storage_root") or PRIMARY_ROOT,
    )


def _row_example(path_template: PathTemplate, samples: Samples) -> str:
    """One line for the list: the path template's full path with sample values."""
    preview = preview_path_template(_draft(path_template.type, path_template.body), samples)
    return "/".join(p for p in (preview.folder, preview.filename) if p)


def _wants_preview(post: UiPost) -> bool:
    return text(post.form, "intent") == "preview"


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    choices = _choices()
    with transaction(write=False) as db:
        rows = path_templates.list_studio_path_templates(db)
        project_folder = describe_project_folder(db)
        examples = {p.key: _row_example(p, choices["samples"]) for p in rows}
    defaults = {"type": PathType.COPY.value, "storage_root": PRIMARY_ROOT}
    full = {"path_templates": rows, "examples": examples, "values": defaults, **choices}
    full["project_folder"] = project_folder
    full.update(context or {})
    if "preview_of" in full:
        full["preview"] = preview_path_template(full.pop("preview_of"), choices["samples"])
    return render(request, "path_templates.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        path_template = get_by_uuid(db, PathTemplate, uuid)
        names_folders = path_templates.names_project_folders(db, path_template)
    defaults = {
        "label": path_template.label,
        "folder": path_template.folder,
        "file_name": path_template.file_name or "",
        "storage_root": path_template.storage_root_key,
        "create_on_project_start": path_template.create_on_project_start,
        "version": str(path_template.version),
    }
    full = {"path_template": path_template, "values": defaults, **_choices(), **context}
    full["names_project_folders"] = names_folders
    full["preview"] = preview_path_template(
        _draft(path_template.type, full["values"]), full["samples"]
    )
    return render(request, "path_template_edit.html", me, full, status)


@router.get("")
def list_path_templates(request: Request, me: Manager) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_path_template(request: Request, post: ManagerPost) -> HTMLResponse:
    fields = _clean(values(post.form, CREATE_FIELDS))
    fields["create_on_project_start"] = checked(post.form, "create_on_project_start")
    if _wants_preview(post):
        context = {"values": fields, "notice": PREVIEW_ONLY}
        context["preview_of"] = _draft(fields.get("type") or "", fields)
        return _list_page(request, post.user, context)
    try:
        data = build(PathTemplateCreate, fields)
        with transaction(write=True) as db:
            created = path_templates.create_path_template(db, post.user.actor, data)
    except AppError as error:
        return _list_page(request, post.user, {"error": error, "values": fields}, error.status)
    return _list_page(request, post.user, {"notice": f"Added {created.key}."})


@router.post("/project-folder")
def choose_project_folder(request: Request, post: ManagerPost) -> HTMLResponse:
    key = text(post.form, "path_template")
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            set_project_folder(db, post.user.actor, key, version or None)
    except AppError as error:
        return _list_page(request, post.user, {"error": error}, error.status)
    return _list_page(request, post.user, {"notice": f"New project folders are named by {key}."})


@router.get("/{uuid}")
def edit_path_template(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_path_template(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    fields = _clean(values(post.form, [*TEMPLATE_FIELDS, "version"]))
    fields["create_on_project_start"] = checked(post.form, "create_on_project_start")
    if _wants_preview(post):
        context = {"values": {**fields, "version": text(post.form, "version")}}
        return _edit_page(request, post.user, uuid, {**context, "notice": PREVIEW_ONLY})
    try:
        version = record_version(fields.pop("version"))
        data = build(PathTemplateUpdate, fields)
        with transaction(write=True) as db:
            path_templates.update_path_template(db, post.user.actor, uuid, data, version)
    except AppError as error:
        context = {"error": error, "values": {**fields, "version": text(post.form, "version")}}
        return _edit_page(request, post.user, uuid, context, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/archive")
def archive_path_template(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            path_templates.archive_path_template(db, post.user.actor, uuid, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Archived."})
