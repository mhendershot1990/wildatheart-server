"""Roll endpoints (dev-docs/04 Projects and shoot metadata). Rolls are created by offloads."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, page_request, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import RollStatus
from wah_server.schemas.common import Page
from wah_server.schemas.rolls import RollOut, RollUpdate
from wah_server.services import rolls
from wah_server.services.common import PageRequest

router = APIRouter(tags=["projects"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Writer = Annotated[Principal, Depends(require("shoot_metadata.write"))]
Version = Annotated[int | None, Depends(if_match)]
Paging = Annotated[PageRequest, Depends(page_request)]


@router.get("/projects/{uuid}/rolls", response_model=Page[RollOut])
def list_rolls(
    uuid: str,
    _: Reader,
    page: Paging,
    status: RollStatus | None = None,
    shoot_day: str | None = None,
    camera: str | None = None,
) -> Page[RollOut]:
    filters = rolls.RollFilters(status=status, shoot_day_uuid=shoot_day, camera_uuid=camera)
    with transaction(write=False) as db:
        rows, next_cursor = rolls.list_rolls(db, uuid, filters, page)
        items = [RollOut.model_validate(r) for r in rows]
    return Page[RollOut](items=items, next_cursor=next_cursor)


@router.get("/rolls/{uuid}", response_model=RollOut)
def get_roll(uuid: str, _: Reader) -> RollOut:
    with transaction(write=False) as db:
        return RollOut.model_validate(rolls.get_roll(db, uuid))


@router.patch("/rolls/{uuid}", response_model=RollOut)
def update_roll(uuid: str, body: RollUpdate, principal: Writer, version: Version) -> RollOut:
    with transaction(write=True) as db:
        return RollOut.model_validate(rolls.update_roll(db, principal.actor, uuid, body, version))
