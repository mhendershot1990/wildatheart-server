"""Software: synced launcher/plugin builds; promote, retire, sync now (dev-docs/07)."""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from wah_server.admin_ui.rendering import render
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import SoftwareRelease
from wah_server.services import software, software_sync

router = APIRouter(prefix="/software")
Admin = Annotated[UiUser, Depends(page("software.manage"))]
AdminPost = Annotated[UiPost, Depends(form("software.manage"))]


def _page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        rows = software.list_releases(db)
    settings = get_settings()
    full = {
        "releases": rows,
        "share_path": settings.software_share_path,
        "configured": settings.software_dir is not None,
        **(context or {}),
    }
    return render(request, "software.html", me, full, status)


@router.get("")
def list_software(request: Request, me: Admin) -> HTMLResponse:
    return _page(request, me)


@router.post("/sync")
def sync_now(request: Request, post: AdminPost, background: BackgroundTasks) -> HTMLResponse:
    try:
        software_sync.check_ready(get_settings())
    except AppError as error:
        return _page(request, post.user, {"error": error}, error.status)
    background.add_task(software_sync.sync_in_background, post.user.actor)
    notice = "Sync started. Reload this page in a minute to see new builds."
    return _page(request, post.user, {"notice": notice})


@router.post("/{uuid}/promote")
def promote(request: Request, uuid: str, post: AdminPost) -> HTMLResponse:
    return _act(request, post, lambda db: software.promote(db, post.user.actor, uuid), "Promoted")


@router.post("/{uuid}/retire")
def retire(request: Request, uuid: str, post: AdminPost) -> HTMLResponse:
    return _act(request, post, lambda db: software.retire(db, post.user.actor, uuid), "Retired")


def _act(
    request: Request, post: UiPost, action: Callable[[Session], SoftwareRelease], verb: str
) -> HTMLResponse:
    try:
        with transaction(write=True) as db:
            release = action(db)
            label = f"{release.package.value} {release.version}"
    except AppError as error:
        return _page(request, post.user, {"error": error}, error.status)
    return _page(request, post.user, {"notice": f"{verb} {label}."})
