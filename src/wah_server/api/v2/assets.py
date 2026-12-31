"""Assets of any type, and where their files go."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from wah_server.api.deps import page_request, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.catalog import AssetDraft, AssetIn, AssetOut, PlaceOut
from wah_server.schemas.common import Page
from wah_server.services.catalog import assets
from wah_server.services.catalog.view import asset_out, mounts_of
from wah_server.services.common import PageRequest

router = APIRouter(tags=["catalog"])
Reader = Annotated[Principal, Depends(require("catalog.read"))]
Writer = Annotated[Principal, Depends(require("catalog.write"))]
Paging = Annotated[PageRequest, Depends(page_request)]


@router.get("/assets", response_model=Page[AssetOut])
def list_assets(
    reader: Reader, page: Paging, type: str | None = None, belongs_to: UUID | None = None
) -> Page[AssetOut]:
    with transaction(write=False) as db:
        rows, cursor = assets.list_assets(db, type, belongs_to, page)
        mounts = mounts_of(db, reader.actor)
        return Page(items=[asset_out(row, mounts) for row in rows], next_cursor=cursor)


@router.post("/assets", response_model=AssetOut, status_code=201)
def save_asset(body: AssetIn, writer: Writer, response: Response) -> AssetOut:
    """Record an asset, or add to one it already has (200)."""
    with transaction(write=True) as db:
        asset, is_new = assets.save_asset(db, writer.actor, body)
        response.status_code = 201 if is_new else 200
        return asset_out(asset, mounts_of(db, writer.actor))


@router.post("/place", response_model=PlaceOut)
def ask_place(body: AssetDraft, writer: Writer) -> PlaceOut:
    """Where new files go, before writing them."""
    with transaction(write=False) as db:
        return assets.ask_place(db, writer.actor, body)
