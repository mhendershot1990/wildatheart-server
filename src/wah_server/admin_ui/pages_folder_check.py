"""Folder check: do the share's Category/Program folders match the project folder template?"""

from collections import Counter
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import render
from wah_server.admin_ui.session import UiUser, page
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.services import folder_check, storage_roots
from wah_server.services.project_root import project_root_profile

router = APIRouter(prefix="/folder-check")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]


@router.get("")
def folder_check_page(request: Request, me: Manager, root: str = "") -> HTMLResponse:
    mounts = get_settings().server_mounts
    with transaction(write=False) as db:
        profile = project_root_profile(db)
        roots = [r for r in storage_roots.list_roots(db) if r.key in mounts]
        levels = folder_check.fixed_levels(db)
        chosen = root or profile.storage_root_key
    rows = []
    if chosen in mounts and levels.segments:
        rows = folder_check.check_folders(levels, mounts[chosen])
    context = {
        "template": profile.folder_template,
        "levels": levels,
        "roots": roots,
        "chosen": chosen,
        "mount": mounts.get(chosen),
        "rows": rows,
        "counts": Counter(r.status for r in rows),
        "statuses": [folder_check.DIFFERENT, folder_check.MISSING, folder_check.UNUSED],
    }
    return render(request, "folder_check.html", me, context)
