"""Stored wah-copyd events: list and replay (dev-docs/04 Administration)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.issues import TransferEventOut
from wah_server.schemas.transfers import TransferEventResult
from wah_server.services import transfer_events

router = APIRouter(prefix="/admin", tags=["admin"])
Admin = Annotated[Principal, Depends(require("audit.read"))]


@router.get("/transfer-events", response_model=list[TransferEventOut])
def list_events(_: Admin, unprocessed: bool = False) -> list[TransferEventOut]:
    with transaction(write=False) as db:
        rows = transfer_events.list_events(db, unprocessed=unprocessed)
        return [TransferEventOut.model_validate(r) for r in rows]


@router.post("/transfer-events/{spool_id}/replay", response_model=TransferEventResult)
def replay(spool_id: str, _: Admin) -> TransferEventResult:
    with transaction(write=True) as db:
        return TransferEventResult(result=transfer_events.replay(db, spool_id))
