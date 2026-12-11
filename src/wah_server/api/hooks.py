"""/hooks: the only endpoint a copy_agent key needs besides the uploads (dev-docs/04)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.transfers import TransferEventIn, TransferEventResult
from wah_server.services import transfer_events

router = APIRouter(prefix="/hooks", tags=["transfer events"])
Reporter = Annotated[Principal, Depends(require("transfer.report"))]


@router.post("/transfer/events", response_model=TransferEventResult)
def receive_event(body: TransferEventIn, principal: Reporter) -> TransferEventResult:
    """Always 200 once stored, so the sender can delete its spool file (dev-docs/03 spool)."""
    with transaction(write=True) as db:
        return TransferEventResult(result=transfer_events.ingest(db, principal, body))
