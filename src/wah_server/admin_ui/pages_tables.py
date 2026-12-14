"""Tables: a read-only look at every database table, with a column filter and page links."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from wah_server.admin_ui.rendering import render
from wah_server.admin_ui.session import UiUser, page
from wah_server.db.engine import transaction
from wah_server.services import table_viewer

router = APIRouter(prefix="/tables")
Admin = Annotated[UiUser, Depends(page("admin.read"))]


@router.get("")
def table_list(request: Request, me: Admin) -> HTMLResponse:
    with transaction(write=False) as db:
        tables = table_viewer.list_tables(db)
    return render(request, "tables.html", me, {"tables": tables})


class RowQuery(BaseModel):
    """`?column=&q=&page=` on a table's page."""

    column: str = ""
    q: str = ""
    page: int = 1


@router.get("/{name}")
def table_view(
    request: Request, me: Admin, name: str, query: Annotated[RowQuery, Query()]
) -> HTMLResponse:
    with transaction(write=False) as db:
        rows = table_viewer.read_rows(db, name, query.column, query.q, query.page)
    context = {"name": name, "result": rows, "filters": {"column": query.column, "q": query.q}}
    return render(request, "table_view.html", me, context)
