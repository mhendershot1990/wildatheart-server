"""The schema in use, to read. It only changes through schema.yml."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from wah_server.admin_ui.rendering import render
from wah_server.admin_ui.session import UiUser, page
from wah_server.db.engine import transaction
from wah_server.services.catalog.schema_store import find_schema

router = APIRouter(prefix="/schema")


@router.get("")
def show(request: Request, me: Annotated[UiUser, Depends(page("catalog.manage"))]) -> HTMLResponse:
    with transaction(write=False) as db:
        schema = find_schema(db)
    return render(request, "schema.html", me, {"schema": schema})
