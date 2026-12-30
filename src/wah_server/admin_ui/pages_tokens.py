"""All tokens: every word in braces a path, name or code can use."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import render
from wah_server.admin_ui.session import UiUser, page
from wah_server.db.engine import transaction
from wah_server.db.types import utcnow
from wah_server.services.path_tokens import token_groups

router = APIRouter(prefix="/tokens")
Manager = Annotated[UiUser, Depends(page("pipeline.manage"))]


@router.get("")
def list_tokens(request: Request, me: Manager) -> HTMLResponse:
    with transaction(write=False) as db:
        context = {"token_groups": token_groups(db), "year": utcnow().year}
    return render(request, "tokens.html", me, context)
