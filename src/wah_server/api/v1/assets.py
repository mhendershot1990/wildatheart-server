"""Asset endpoints: clips and tool outputs alike (dev-docs/04 Assets)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, page_request, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import Asset
from wah_server.schemas.assets import AssetCreate, AssetDetail, AssetOut, AssetUpdate
from wah_server.schemas.common import Page
from wah_server.services import assets
from wah_server.services.asset_view import asset_detail, asset_out
from wah_server.services.assets import AssetFilters
from wah_server.services.common import PageRequest, get_by_uuid

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Writer = Annotated[Principal, Depends(require("assets.write"))]
Version = Annotated[int | None, Depends(if_match)]
Paging = Annotated[PageRequest, Depends(page_request)]
Filters = Annotated[AssetFilters, Depends()]


@router.get("/assets", response_model=Page[AssetOut])
def list_assets(_: Reader, page: Paging, filters: Filters) -> Page[AssetOut]:
    with transaction(write=False) as db:
        rows, next_cursor = assets.list_assets(db, filters, page)
        items = [asset_out(a) for a in rows]
    return Page[AssetOut](items=items, next_cursor=next_cursor)


@router.post("/projects/{uuid}/assets", response_model=AssetOut, status_code=201)
def register_asset(uuid: str, body: AssetCreate, principal: Writer) -> AssetOut:
    with transaction(write=True) as db:
        asset = assets.register_asset(db, principal.actor, uuid, body)
        return asset_out(asset)


@router.get("/assets/{uuid}", response_model=AssetDetail)
def get_asset(uuid: str, principal: Reader) -> AssetDetail:
    """With its files in every place, and what was made from it."""
    with transaction(write=False) as db:
        asset = get_by_uuid(db, Asset, uuid)
        return asset_detail(db, asset, principal.actor.workstation_id)


@router.patch("/assets/{uuid}", response_model=AssetOut)
def update_asset(uuid: str, body: AssetUpdate, principal: Writer, version: Version) -> AssetOut:
    with transaction(write=True) as db:
        asset = assets.update_asset(db, principal, uuid, body, version)
        return asset_out(asset)
