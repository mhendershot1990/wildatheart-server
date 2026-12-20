"""Studio-wide path profiles: list, add, edit, archive (dev-docs/02 path_profiles)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import build, checked, record_version, render, text, values
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import PRIMARY_ROOT, PathProfile, ProfileApp, ProfileScope
from wah_server.schemas.assets import PathProfileCreate, PathProfileUpdate
from wah_server.services import asset_types, path_profiles, storage_roots
from wah_server.services.common import get_by_uuid
from wah_server.services.path_preview import (
    ProfileDraft,
    Samples,
    load_samples,
    preview_profile,
)
from wah_server.services.path_tokens import token_groups

router = APIRouter(prefix="/path-profiles")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]
TEMPLATE_FIELDS = [
    "label",
    "folder_template",
    "filename_template",
    "version_padding",
    "app",
    "storage_root",
    "scope",
]
CREATE_FIELDS = ["key", "asset_type", *TEMPLATE_FIELDS]
PREVIEW_ONLY = "Preview only: nothing was saved."


def _clean(fields: dict[str, Any]) -> dict[str, Any]:
    """An empty file name template means "none"; an unsent root or scope means the default."""
    if fields.get("filename_template") == "":
        fields["filename_template"] = None
    if fields.get("asset_type") == "":
        fields["asset_type"] = None  # a folder-only profile
    return {k: v for k, v in fields.items() if not (k in {"storage_root", "scope"} and v == "")}


def _choices() -> dict[str, Any]:
    with transaction(write=False) as db:
        types = asset_types.list_asset_types(db)
        roots = storage_roots.list_roots(db)
        tokens = token_groups(db)
        samples = load_samples(db)
    return {
        "asset_types": types,
        "apps": list(ProfileApp),
        "roots": roots,
        "scopes": list(ProfileScope),
        "token_groups": tokens,
        "samples": samples,
    }


def _draft(key: str, fields: dict[str, Any]) -> ProfileDraft:
    """A form's values (saved, typed or partly missing) as something to preview."""
    padding = str(fields.get("version_padding") or "")
    return ProfileDraft(
        key=key,
        folder_template=fields.get("folder_template") or "",
        filename_template=fields.get("filename_template") or "",
        storage_root=fields.get("storage_root") or PRIMARY_ROOT,
        scope=fields.get("scope") or ProfileScope.PROJECT.value,
        app=fields.get("app") or ProfileApp.ANY.value,
        version_padding=int(padding) if padding in {"1", "2", "3", "4", "5", "6"} else 3,
    )


def _row_example(profile: PathProfile, samples: Samples) -> str:
    """One line for the list: the profile's full path with sample values."""
    fields = {
        "folder_template": profile.folder_template,
        "filename_template": profile.filename_template,
        "storage_root": profile.storage_root.key,
        "scope": profile.scope.value,
        "app": profile.app.value,
        "version_padding": str(profile.version_padding),
    }
    preview = preview_profile(_draft(profile.key, fields), samples)
    parts = [preview.project_folder, preview.folder, preview.filename]
    return "/".join(p for p in parts if p)


def _wants_preview(post: UiPost) -> bool:
    return text(post.form, "intent") == "preview"


def _list_page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    choices = _choices()
    with transaction(write=False) as db:
        rows = path_profiles.list_global_profiles(db)
        examples = {p.key: _row_example(p, choices["samples"]) for p in rows}
    defaults = {"version_padding": "3", "app": ProfileApp.ANY.value, "storage_root": PRIMARY_ROOT}
    full = {"profiles": rows, "examples": examples, "values": defaults, **choices}
    full.update(context or {})
    if "preview_of" in full:
        full["preview"] = preview_profile(full.pop("preview_of"), choices["samples"])
    return render(request, "path_profiles.html", me, full, status)


def _edit_page(
    request: Request, me: UiUser, uuid: str, context: dict[str, Any], status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        profile = get_by_uuid(db, PathProfile, uuid)
    defaults = {
        "label": profile.label,
        "folder_template": profile.folder_template,
        "filename_template": profile.filename_template or "",
        "version_padding": str(profile.version_padding),
        "app": profile.app.value,
        "storage_root": profile.storage_root.key,
        "scope": profile.scope.value,
        "create_on_project_start": profile.create_on_project_start,
        "version": str(profile.version),
    }
    full = {"profile": profile, "values": defaults, **_choices(), **context}
    full["preview"] = preview_profile(_draft(profile.key, full["values"]), full["samples"])
    return render(request, "path_profile_edit.html", me, full, status)


@router.get("")
def list_profiles(request: Request, me: Manager) -> HTMLResponse:
    return _list_page(request, me)


@router.post("")
def create_profile(request: Request, post: ManagerPost) -> HTMLResponse:
    fields = _clean(values(post.form, CREATE_FIELDS))
    fields["create_on_project_start"] = checked(post.form, "create_on_project_start")
    if _wants_preview(post):
        context = {"values": fields, "notice": PREVIEW_ONLY}
        context["preview_of"] = _draft(fields.get("key") or "", fields)
        return _list_page(request, post.user, context)
    try:
        data = build(PathProfileCreate, fields)
        with transaction(write=True) as db:
            created = path_profiles.create_profile(db, post.user.actor, data)
    except AppError as error:
        return _list_page(request, post.user, {"error": error, "values": fields}, error.status)
    return _list_page(request, post.user, {"notice": f"Added {created.key}."})


@router.get("/{uuid}")
def edit_profile(request: Request, uuid: str, me: Manager) -> HTMLResponse:
    return _edit_page(request, me, uuid, {})


@router.post("/{uuid}")
def update_profile(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    fields = _clean(values(post.form, [*TEMPLATE_FIELDS, "version"]))
    fields["create_on_project_start"] = checked(post.form, "create_on_project_start")
    if _wants_preview(post):
        context = {"values": {**fields, "version": text(post.form, "version")}}
        return _edit_page(request, post.user, uuid, {**context, "notice": PREVIEW_ONLY})
    try:
        version = record_version(fields.pop("version"))
        data = build(PathProfileUpdate, fields)
        with transaction(write=True) as db:
            path_profiles.update_profile(db, post.user.actor, uuid, data, version)
    except AppError as error:
        context = {"error": error, "values": {**fields, "version": text(post.form, "version")}}
        return _edit_page(request, post.user, uuid, context, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Saved."})


@router.post("/{uuid}/archive")
def archive_profile(request: Request, uuid: str, post: ManagerPost) -> HTMLResponse:
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            path_profiles.archive_profile(db, post.user.actor, uuid, version)
    except AppError as error:
        return _edit_page(request, post.user, uuid, {"error": error}, error.status)
    return _edit_page(request, post.user, uuid, {"notice": "Archived."})
