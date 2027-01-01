"""Assets of any type, and where their files go."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response

from wah_server.api.deps import if_match, page_request
from wah_server.api.v2.deps import allowed
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import CatalogAsset
from wah_server.schemas.catalog import (
    AssetDraft,
    AssetEdit,
    AssetIn,
    AssetOut,
    Choices,
    PathPreviewIn,
    PathPreviewOut,
    PlaceOut,
    PresetIn,
    ReserveIn,
    ReservePreview,
)
from wah_server.schemas.common import Page
from wah_server.services.catalog import assets, choices, copy_paths, edit, presets, reserve
from wah_server.services.catalog.sidecars import save_with_sidecars
from wah_server.services.catalog.similar import similar
from wah_server.services.catalog.view import assets_out
from wah_server.services.common import PageRequest, get_by_uuid

router = APIRouter(tags=["catalog"])
Reader = Annotated[Principal, Depends(allowed("read"))]
Writer = Annotated[Principal, Depends(allowed("write"))]
Paging = Annotated[PageRequest, Depends(page_request)]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/assets", response_model=Page[AssetOut])
def list_assets(
    reader: Reader, page: Paging, wanted: Annotated[assets.AssetFilter, Depends()]
) -> Page[AssetOut]:
    with transaction(write=False) as db:
        rows, cursor = assets.list_assets(db, wanted, page)
        return Page(items=assets_out(db, reader.actor, rows), next_cursor=cursor)


@router.get("/assets/similar", response_model=list[AssetOut])
def list_similar(
    reader: Reader,
    type: str,
    name: Annotated[str, Query(min_length=1)],
    belongs_to: UUID | None = None,
) -> list[AssetOut]:
    """Close matches to show before adding one, e.g. "Mens Retreat" and "Men's Retreat"."""
    with transaction(write=False) as db:
        return assets_out(db, reader.actor, similar(db, type, belongs_to, name))


@router.get("/assets/{asset_id}", response_model=AssetOut)
def get_asset(asset_id: UUID, reader: Reader) -> AssetOut:
    with transaction(write=False) as db:
        return assets_out(db, reader.actor, [get_by_uuid(db, CatalogAsset, str(asset_id))])[0]


@router.post("/assets", response_model=AssetOut, status_code=201)
def save_asset(body: AssetIn, writer: Writer, response: Response) -> AssetOut:
    """Record an asset, or add to one it already has (200)."""
    with transaction(write=True) as db:
        asset, is_new = save_with_sidecars(db, writer.actor, body)
        response.status_code = 201 if is_new else 200
        return assets_out(db, writer.actor, [asset])[0]


@router.patch("/assets/{asset_id}", response_model=AssetOut)
def edit_asset(asset_id: UUID, body: AssetEdit, writer: Writer, version: Version) -> AssetOut:
    """A person's correction. With If-Match, 409 if someone else changed it first."""
    with transaction(write=True) as db:
        asset = edit.edit_asset(db, writer.actor, str(asset_id), body, version)
        return assets_out(db, writer.actor, [asset])[0]


@router.delete("/assets/{asset_id}", status_code=204)
def remove_asset(asset_id: UUID, writer: Writer, version: Version) -> None:
    """Take away an asset without files, or give back a reserved path. Never touches a drive."""
    with transaction(write=True) as db:
        edit.remove_asset(db, writer.actor, str(asset_id), version)


@router.get("/copy-choices", response_model=Choices)
def get_copy_choices(writer: Writer, home: UUID | None = None) -> Choices:
    """For a copying tool: where files can go, one step at a time, and what they can be."""
    with transaction(write=False) as db:
        return choices.copy_choices(db, writer.actor, home)


@router.get("/export-choices", response_model=Choices)
def get_export_choices(writer: Writer, home: UUID | None = None) -> Choices:
    """The same steps for a tool that makes new files: every type with a folder."""
    with transaction(write=False) as db:
        return choices.export_choices(db, writer.actor, home)


@router.get("/browse-choices", response_model=Choices)
def get_browse_choices(reader: Reader, home: UUID | None = None) -> Choices:
    """The same steps for finding files: every type and its fields, without paths."""
    with transaction(write=False) as db:
        return choices.browse_choices(db, reader.actor, home)


@router.post("/path-preview", response_model=PathPreviewOut)
def preview_path(body: PathPreviewIn, _: Writer) -> PathPreviewOut:
    """Where a path someone is making would put files. Saves nothing."""
    with transaction(write=False) as db:
        return copy_paths.preview_path(db, body)


@router.put("/paths", status_code=204)
def save_path(body: PresetIn, writer: Writer) -> None:
    """Save a path for a type of thing, for everyone to use."""
    with transaction(write=True) as db:
        presets.save_preset(db, writer.actor, body)


@router.delete("/paths", status_code=204)
def remove_path(type: str, name: str, writer: Writer) -> None:
    """Files already written there stay where they are."""
    with transaction(write=True) as db:
        presets.remove_preset(db, writer.actor, type, name)


@router.post("/place", response_model=PlaceOut)
def ask_place(body: AssetDraft, writer: Writer) -> PlaceOut:
    """The folder new files go in, when they keep their own names."""
    with transaction(write=False) as db:
        return assets.ask_place(db, writer.actor, body)


@router.post("/reserve", response_model=AssetOut)
def reserve_paths(body: ReserveIn, writer: Writer) -> AssetOut:
    """Hold the paths, and the next number, for files a tool is about to write."""
    with transaction(write=True) as db:
        asset = reserve.reserve(db, writer.actor, body)
        return assets_out(db, writer.actor, [asset])[0]


@router.post("/reserve-preview", response_model=ReservePreview)
def preview_reserve(body: ReserveIn, writer: Writer) -> ReservePreview:
    """Where those files would go. Saves and holds nothing."""
    with transaction(write=False) as db:
        return reserve.preview(db, writer.actor, body)
