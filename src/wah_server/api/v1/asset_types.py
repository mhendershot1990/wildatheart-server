"""Asset type endpoints (dev-docs/04 Asset types, path profiles and copy rules)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.assets import AssetTypeCreate, AssetTypeOut, AssetTypeUpdate
from wah_server.services import asset_types

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Manager = Annotated[Principal, Depends(require("pipeline.manage"))]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/asset-types", response_model=list[AssetTypeOut])
def list_asset_types(_: Reader, archived: bool = False) -> list[AssetTypeOut]:
    with transaction(write=False) as db:
        rows = asset_types.list_asset_types(db, include_archived=archived)
        return [AssetTypeOut.model_validate(t) for t in rows]


@router.post("/asset-types", response_model=AssetTypeOut, status_code=201)
def create_asset_type(body: AssetTypeCreate, principal: Manager) -> AssetTypeOut:
    with transaction(write=True) as db:
        return AssetTypeOut.model_validate(asset_types.create_asset_type(db, principal.actor, body))


@router.patch("/asset-types/{uuid}", response_model=AssetTypeOut)
def update_asset_type(
    uuid: str, body: AssetTypeUpdate, principal: Manager, version: Version
) -> AssetTypeOut:
    with transaction(write=True) as db:
        row = asset_types.update_asset_type(db, principal.actor, uuid, body, version)
        return AssetTypeOut.model_validate(row)


@router.post("/asset-types/{uuid}/archive", response_model=AssetTypeOut)
def archive_asset_type(uuid: str, principal: Manager, version: Version) -> AssetTypeOut:
    with transaction(write=True) as db:
        row = asset_types.archive_asset_type(db, principal.actor, uuid, version)
        return AssetTypeOut.model_validate(row)
