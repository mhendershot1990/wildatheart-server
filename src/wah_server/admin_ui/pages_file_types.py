"""File types: which extensions are video, audio, stills, frames; what is clutter."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import record_version, render, text
from wah_server.admin_ui.session import UiPost, UiUser, form, page
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.services import file_types

router = APIRouter(prefix="/file-types")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]
ManagerPost = Annotated[UiPost, Depends(form("pipeline.manage"))]

# Shown on the page; the kinds themselves are fixed in code (FileTypes).
SECTIONS = {
    "video": ("Video", "Each file is a clip of its own (on cards no camera rule claims)."),
    "audio": ("Audio", "Each file is an audio clip, e.g. a sound recorder's WAVs."),
    "still": ("Stills", "Each file is a still, unless it's part of a frame sequence."),
    "frame": (
        "Frame sequences",
        "Numbered files of these types in one folder (3 or more) are one clip. Keep in step "
        "with wah-copyd's frame formats.",
    ),
    "ignored_file": ("Ignored file names", "Copied, but never part of a clip."),
    "ignored_folder": ("Ignored folder names", "Everything inside is copied, never in a clip."),
}


def _page(
    request: Request, me: UiUser, context: dict[str, Any] | None = None, status: int = 200
) -> HTMLResponse:
    with transaction(write=False) as db:
        lists = file_types.list_lists(db)
    full = {"lists": lists, "sections": SECTIONS, "drafts": {}, **(context or {})}
    return render(request, "file_types.html", me, full, status)


@router.get("")
def show(request: Request, me: Manager) -> HTMLResponse:
    return _page(request, me)


@router.post("/{kind}")
def save(request: Request, kind: str, post: ManagerPost) -> HTMLResponse:
    raw = text(post.form, "entries", strip=False)
    try:
        entries = file_types.parse_entries(kind, raw)
        version = record_version(text(post.form, "version"))
        with transaction(write=True) as db:
            file_types.update_list(db, post.user.actor, kind, entries, version or None)
    except AppError as error:
        return _page(request, post.user, {"error": error, "drafts": {kind: raw}}, error.status)
    label = SECTIONS.get(kind, (kind, ""))[0]
    return _page(request, post.user, {"notice": f"Saved {label}."})
