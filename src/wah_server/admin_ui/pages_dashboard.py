"""Dashboard: server health and counts, recent backups, "Back up now"."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import render
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.auth.permissions import is_allowed
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.services import backups, summary

router = APIRouter()
Reader = Annotated[UiUser, Depends(page("admin.read"))]
BackupPost = Annotated[UiPost, Depends(form("admin.backup"))]
RECENT_BACKUPS = 10


def _dashboard(
    request: Request, me: UiUser, context: dict[str, object] | None = None
) -> HTMLResponse:
    settings = get_settings()
    with transaction(write=False) as db:
        stats = summary.admin_summary(db, settings)
    page_context = {
        "summary": stats,
        "backups": backups.recent_backups(settings, RECENT_BACKUPS),
        "can_back_up": is_allowed(me.principal, "admin.backup"),
        **(context or {}),
    }
    return render(request, "dashboard.html", me, page_context)


@router.get("")
def dashboard(request: Request, me: Reader) -> HTMLResponse:
    return _dashboard(request, me)


@router.post("/backups")
def back_up_now(request: Request, post: BackupPost, tasks: BackgroundTasks) -> HTMLResponse:
    """Same as POST /api/v1/admin/backups: claim the slot, run after the response."""
    try:
        with transaction(write=True) as db:
            backups.request_backup(db, post.user.actor)
    except AppError as error:
        if error.code == "backup_running":
            return _dashboard(request, post.user, {"notice": "A backup is already running."})
        return _dashboard(request, post.user, {"error": error})
    tasks.add_task(backups.run_requested_backup, get_settings(), post.user.actor)
    notice = "Backup started. Reload this page in a minute to see the result."
    return _dashboard(request, post.user, {"notice": notice})
