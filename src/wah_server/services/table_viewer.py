"""Read-only view of the database tables for the admin panel: list tables, page through rows.

Table names come only from the ORM metadata and filters use bound parameters, so nothing from
the request ever becomes SQL text. Secret columns are masked before they leave this module.
"""

import json
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Any

from sqlalchemy import Column, Select, String, Table, cast, func, select
from sqlalchemy.orm import Session

from wah_server.db.base import Base
from wah_server.errors import AppError
from wah_server.services.audit import SECRET_FIELDS

PAGE_SIZE = 50
MASK = "•••"
CELL_MAX = 80  # characters shown in the cell; the rest is in the tooltip
TITLE_MAX = 2000


@dataclass(frozen=True)
class TableInfo:
    name: str
    rows: int


@dataclass(frozen=True)
class Cell:
    text: str
    full: str | None = None  # the untruncated value, only when `text` was cut short


@dataclass(frozen=True)
class RowsPage:
    columns: list[str]
    filterable: list[str]
    rows: list[list[Cell]]
    total: int
    page: int
    has_next: bool


def list_tables(db: Session) -> list[TableInfo]:
    """Every ORM table with its row count, in dependency order."""
    return [
        TableInfo(table.name, db.scalar(select(func.count()).select_from(table)) or 0)
        for table in Base.metadata.sorted_tables
    ]


def _table(name: str) -> Table:
    table = Base.metadata.tables.get(name)
    if table is None:
        raise AppError(404, "not_found", f"No table named {name!r}.")
    return table


def _is_secret(column: Column[Any]) -> bool:
    return column.name in SECRET_FIELDS


def _filtered(table: Table, stmt: Select[Any], column: str, query: str) -> Select[Any]:
    if not column or not query:
        return stmt
    col = table.columns.get(column)
    if col is None or _is_secret(col):
        raise AppError(422, "validation_failed", f"Can't filter {table.name} by {column!r}.")
    return stmt.where(cast(col, String).contains(query, autoescape=True))


def _as_text(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, date):  # datetime is a date too
        return value.isoformat()
    if isinstance(value, dict | list):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _cell(column: Column[Any], value: Any) -> Cell:
    if _is_secret(column):
        return Cell(MASK)
    text = _as_text(value)
    if len(text) <= CELL_MAX:
        return Cell(text)
    return Cell(text[: CELL_MAX - 1] + "…", text[:TITLE_MAX])


def read_rows(db: Session, name: str, column: str, query: str, page: int) -> RowsPage:
    """One page of a table, newest first by primary key, optionally `column` contains `query`."""
    table = _table(name)
    page = max(page, 1)
    total = db.scalar(_filtered(table, select(func.count()).select_from(table), column, query))
    newest_first = [col.desc() for col in table.primary_key.columns]
    stmt = _filtered(table, select(table), column, query).order_by(*newest_first)
    stmt = stmt.limit(PAGE_SIZE + 1).offset((page - 1) * PAGE_SIZE)
    found = db.execute(stmt).all()
    rows = [
        [_cell(col, value) for col, value in zip(table.columns, row, strict=True)]
        for row in found[:PAGE_SIZE]
    ]
    return RowsPage(
        columns=[col.name for col in table.columns],
        filterable=[col.name for col in table.columns if not _is_secret(col)],
        rows=rows,
        total=total or 0,
        page=page,
        has_next=len(found) > PAGE_SIZE,
    )
