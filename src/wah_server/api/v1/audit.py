"""Read the audit log (admins only), newest first, with cursor pagination."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.admin import AuditEntryOut
from wah_server.schemas.common import Page
from wah_server.services import audit
from wah_server.services.common import PageRequest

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
    filters = {"entity_type": entity_type, "entity_uuid": entity_uuid, "action": action}
    with transaction(write=False) as db:
        rows, next_cursor = audit.list_entries(db, filters, PageRequest(limit, cursor))
    items = [AuditEntryOut.model_validate(r) for r in rows]
    return Page[AuditEntryOut](items=items, next_cursor=next_cursor)
