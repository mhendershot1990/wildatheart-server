"""Files a person has to settle, and paths held for files that never came."""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from wah_server.admin_ui.rendering import render
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.auth.principal import Actor
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import CatalogFile, CatalogFileStatus
from wah_server.services.catalog import files

router = APIRouter(prefix="/files-to-check")
Manager = Annotated[UiUser, Depends(page("catalog.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("catalog.manage"))]

ANSWERS: dict[str, Callable[[Session, Actor, int], CatalogFile]] = {
    "give": files.give_path,
    "reject": files.reject_claim,
    "accept": files.accept_outside,
    "release": files.release_path,
}


def _page(request: Request, me: UiUser, context: dict[str, Any], status: int = 200) -> HTMLResponse:
    with transaction(write=False) as db:
        rows = files.files_to_check(db)
        claimed = {(f.location, f.path_key) for f in rows if f.status is CatalogFileStatus.DISPUTED}
        full = {
            "claims": [f for f in rows if (f.location, f.path_key) in claimed],
            "outside": [f for f in rows if (f.location, f.path_key) not in claimed],
            "reserved": files.reserved_files(db),
            **context,
        }
        return render(request, "files_to_check.html", me, full, status)


@router.get("")
def show(request: Request, me: Manager) -> HTMLResponse:
    return _page(request, me, {})


@router.post("/{file_id}/{answer}")
def settle(request: Request, file_id: int, answer: str, post: ManagerPost) -> HTMLResponse:
    if answer not in ANSWERS:
        raise AppError(404, "not_found", "There is no such answer.")
    try:
        with transaction(write=True) as db:
            ANSWERS[answer](db, post.user.actor, file_id)
    except AppError as error:
        return _page(request, post.user, {"error": error}, error.status)
    return _page(request, post.user, {"notice": "Settled. No file on a drive was touched."})
