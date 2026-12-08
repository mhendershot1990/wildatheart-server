"""Audit log: newest first, filter by entity type and action, "older" pages by cursor."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import render
from wah_server.admin_ui.session import UiUser, page
from wah_server.db.engine import transaction
from wah_server.services import audit
from wah_server.services.common import PageRequest

router = APIRouter(prefix="/audit")
Auditor = Annotated[UiUser, Depends(page("audit.read"))]
PAGE_SIZE = 50


@router.get("")
def audit_log(
    request: Request,
    me: Auditor,
    entity_type: str = "",
    action: str = "",
    cursor: str | None = None,
) -> HTMLResponse:
    filters = {"entity_type": entity_type or None, "action": action or None}
    with transaction(write=False) as db:
        rows, next_cursor = audit.list_entries(db, filters, PageRequest(PAGE_SIZE, cursor))
        choices = audit.filter_choices(db)
    context = {
        "entries": rows,
        "next_cursor": next_cursor,
        "choices": choices,
        "filters": {"entity_type": entity_type, "action": action},
    }
    return render(request, "audit.html", me, context)
