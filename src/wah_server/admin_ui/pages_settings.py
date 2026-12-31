"""Settings: links to every page an admin only needs now and then."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.navigation import SETTINGS
from wah_server.admin_ui.rendering import render
from wah_server.admin_ui.session import UiUser, page

router = APIRouter(prefix="/settings")


@router.get("")
def show(request: Request, me: Annotated[UiUser, Depends(page("admin.read"))]) -> HTMLResponse:
    return render(request, "settings.html", me, {"groups": SETTINGS})
