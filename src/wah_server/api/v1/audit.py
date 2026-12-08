"""Read the audit log (admins only), newest first, with cursor pagination."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import AuditLog
from wah_server.schemas.admin import AuditEntryOut
from wah_server.schemas.common import Page

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/audit", response_model=Page[AuditEntryOut])
def list_audit(
    _: Annotated[Principal, Depends(require("audit.read"))],
    entity_type: str | None = None,
    entity_uuid: str | None = None,
    action: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
) -> Page[AuditEntryOut]:
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit + 1)
    filters = {"entity_type": entity_type, "entity_uuid": entity_uuid, "action": action}
    for column, value in filters.items():
        if value is not None:
            stmt = stmt.where(getattr(AuditLog, column) == value)
    if cursor is not None and cursor.isdigit():
        stmt = stmt.where(AuditLog.id < int(cursor))
    with transaction(write=False) as db:
        rows = list(db.scalars(stmt))
    items = [AuditEntryOut.model_validate(r) for r in rows[:limit]]
    next_cursor = str(rows[limit - 1].id) if len(rows) > limit else None
    return Page[AuditEntryOut](items=items, next_cursor=next_cursor)
