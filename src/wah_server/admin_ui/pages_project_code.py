"""Project code and folder name: what New project suggests and makes (dev-docs/02 config)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import record_version, render, text
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import PathType
from wah_server.services import path_templates, project_code
from wah_server.services.path_tokens import field_samples
from wah_server.services.project_root import describe_project_folder, set_project_folder

router = APIRouter(prefix="/project-code")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]


def _page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        saved = project_code.describe_template(db)
        samples = field_samples(db)
        folder = describe_project_folder(db)
        paths = path_templates.list_studio_path_templates(db)
    full = {"saved": saved, "draft": saved.template or "", "samples": samples}
    full["project_folder"] = folder
    full["folder_paths"] = [p for p in paths if p.type is PathType.FOLDER]
    full["year"] = utcnow().year
    full.update(context or {})
    return render(request, "project_code.html", me, full, status)


def _preview(draft: str) -> dict[str, Any]:
    """The typed template's sample code, or why it would be refused; saves nothing."""
    try:
        with transaction(write=False) as db:
            project_code.validate_code_template(db, draft)
            sample = project_code.sample_code(db, draft)
    except AppError as error:
        return {"error": error, "draft": draft}
    return {"draft": draft, "preview": sample, "notice": "Preview only: nothing was saved."}


@router.get("")
def show(request: Request, me: Manager) -> HTMLResponse:
    return _page(request, me)


@router.post("")
def save(request: Request, post: ManagerPost) -> HTMLResponse:
    draft = text(post.form, "template")
    if text(post.form, "intent") == "preview" and draft:
        return _page(request, post.user, _preview(draft))
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            project_code.set_code_template(db, post.user.actor, draft, version or None)
    except AppError as error:
        return _page(request, post.user, {"error": error, "draft": draft}, error.status)
    notice = "Saved." if draft else "Cleared: project codes are typed freely."
    return _page(request, post.user, {"notice": notice})


@router.post("/folder")
def choose_project_folder(request: Request, post: ManagerPost) -> HTMLResponse:
    key = text(post.form, "path_template")
    try:
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            set_project_folder(db, post.user.actor, key, version or None)
    except AppError as error:
        return _page(request, post.user, {"error": error}, error.status)
    return _page(request, post.user, {"notice": "Saved. New project folders use this path."})
