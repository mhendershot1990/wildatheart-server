"""Clip, clip-metadata and offload listing endpoints (dev-docs/04 Clips, Offloads)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from wah_server.api.deps import if_match, page_request, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import (
    Clip,
    ClipStatus,
    CopyStatus,
    MetadataStatus,
    OffloadStatus,
    PlanState,
)
from wah_server.schemas.clips import (
    ClipDetail,
    ClipOut,
    ClipUpdate,
    MediaFileOut,
    MediaFilePage,
    MetadataPage,
    MetadataResult,
)
from wah_server.schemas.common import Page
from wah_server.schemas.offloads import OffloadOut
from wah_server.services import clip_metadata, media_queries
from wah_server.services.clip_view import clip_detail
from wah_server.services.common import PageRequest, get_by_uuid
from wah_server.services.media_queries import ClipFilters

router = APIRouter(tags=["clips"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Editor = Annotated[Principal, Depends(require("clips.edit"))]
Reporter = Annotated[Principal, Depends(require("transfer.report"))]
Version = Annotated[int | None, Depends(if_match)]
Paging = Annotated[PageRequest, Depends(page_request)]


@router.get("/offloads", response_model=Page[OffloadOut])
def list_offloads(
    _: Reader, page: Paging, project: str | None = None, status: OffloadStatus | None = None
) -> Page[OffloadOut]:
    with transaction(write=False) as db:
        rows, next_cursor = media_queries.list_offloads(db, project, status, page)
        items = [OffloadOut.model_validate(o) for o in rows]
    return Page[OffloadOut](items=items, next_cursor=next_cursor)


@router.get("/offloads/{uuid}/files", response_model=MediaFilePage)
def list_files(
    uuid: str,
    _: Reader,
    copy_status: CopyStatus | None = None,
    plan_state: PlanState | None = None,
    cursor: int | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> MediaFilePage:
    with transaction(write=False) as db:
        status = (copy_status, plan_state)
        rows, next_cursor = media_queries.list_files(db, uuid, status, cursor, limit)
        return MediaFilePage(
            items=[MediaFileOut.model_validate(f) for f in rows], next_cursor=next_cursor
        )


@router.post("/offloads/{uuid}/clip-metadata", response_model=MetadataResult)
def add_metadata_page(uuid: str, body: MetadataPage, _: Reporter) -> MetadataResult:
    with transaction(write=True) as db:
        return clip_metadata.add_page(db, uuid, body)


@router.get("/projects/{uuid}/clips", response_model=Page[ClipOut])
def list_clips(
    uuid: str,
    _: Reader,
    page: Paging,
    roll: str | None = None,
    status: ClipStatus | None = None,
    metadata_status: MetadataStatus | None = None,
) -> Page[ClipOut]:
    filters = ClipFilters(roll, status, metadata_status)
    with transaction(write=False) as db:
        rows, next_cursor = media_queries.list_clips(db, uuid, filters, page)
        items = [ClipOut.model_validate(c) for c in rows]
    return Page[ClipOut](items=items, next_cursor=next_cursor)


@router.get("/clips/{uuid}", response_model=ClipDetail)
def get_clip(uuid: str, principal: Reader) -> ClipDetail:
    """With its files and proxies; paths are for the calling workstation (X-WAH-Workstation)."""
    with transaction(write=False) as db:
        clip = get_by_uuid(db, Clip, uuid)
        return clip_detail(db, clip, principal.actor.workstation_id)


@router.patch("/clips/{uuid}", response_model=ClipDetail)
def update_clip(uuid: str, body: ClipUpdate, principal: Editor, version: Version) -> ClipDetail:
    with transaction(write=True) as db:
        clip = clip_metadata.update_clip(db, principal.actor, uuid, body, version)
        return clip_detail(db, clip, principal.actor.workstation_id)
