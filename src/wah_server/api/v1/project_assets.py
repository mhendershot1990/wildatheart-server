"""Project asset (tool output) endpoints (dev-docs/04 Project assets)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, page_request, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import ProjectAsset
from wah_server.schemas.assets import AssetCreate, AssetOut, AssetUpdate
from wah_server.schemas.common import Page
from wah_server.services import project_assets
from wah_server.services.common import PageRequest, get_by_uuid

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Writer = Annotated[Principal, Depends(require("assets.write"))]
Version = Annotated[int | None, Depends(if_match)]
Paging = Annotated[PageRequest, Depends(page_request)]


@router.get("/projects/{uuid}/assets", response_model=Page[AssetOut])
def list_assets(
    uuid: str, _: Reader, page: Paging, asset_type: str | None = None
) -> Page[AssetOut]:
    with transaction(write=False) as db:
        rows, next_cursor = project_assets.list_assets(db, uuid, asset_type, page)
        items = [AssetOut.model_validate(a) for a in rows]
    return Page[AssetOut](items=items, next_cursor=next_cursor)


@router.post("/projects/{uuid}/assets", response_model=AssetOut, status_code=201)
def register_asset(uuid: str, body: AssetCreate, principal: Writer) -> AssetOut:
    with transaction(write=True) as db:
        asset = project_assets.register_asset(db, principal.actor, uuid, body)
        return AssetOut.model_validate(asset)


@router.get("/assets/{uuid}", response_model=AssetOut)
def get_asset(uuid: str, _: Reader) -> AssetOut:
    with transaction(write=False) as db:
        return AssetOut.model_validate(get_by_uuid(db, ProjectAsset, uuid))


@router.patch("/assets/{uuid}", response_model=AssetOut)
def update_asset(uuid: str, body: AssetUpdate, principal: Writer, version: Version) -> AssetOut:
    with transaction(write=True) as db:
        asset = project_assets.update_asset(db, principal, uuid, body, version)
        return AssetOut.model_validate(asset)
