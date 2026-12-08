"""Shoot day and camera endpoints (dev-docs/04 Projects and shoot metadata)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, page_request, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.common import Page
from wah_server.schemas.projects import (
    CameraCreate,
    CameraOut,
    CameraUpdate,
    ShootDayCreate,
    ShootDayOut,
    ShootDayUpdate,
)
from wah_server.services import shoot_metadata
from wah_server.services.common import PageRequest

router = APIRouter(tags=["projects"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Writer = Annotated[Principal, Depends(require("shoot_metadata.write"))]
Version = Annotated[int | None, Depends(if_match)]
Paging = Annotated[PageRequest, Depends(page_request)]


@router.get("/projects/{uuid}/shoot-days", response_model=Page[ShootDayOut])
def list_shoot_days(uuid: str, _: Reader, page: Paging) -> Page[ShootDayOut]:
    with transaction(write=False) as db:
        rows, next_cursor = shoot_metadata.list_shoot_days(db, uuid, page)
        items = [ShootDayOut.model_validate(d) for d in rows]
    return Page[ShootDayOut](items=items, next_cursor=next_cursor)


@router.post("/projects/{uuid}/shoot-days", response_model=ShootDayOut, status_code=201)
def create_shoot_day(uuid: str, body: ShootDayCreate, principal: Writer) -> ShootDayOut:
    with transaction(write=True) as db:
        day = shoot_metadata.create_shoot_day(db, principal.actor, uuid, body)
        return ShootDayOut.model_validate(day)


@router.patch("/shoot-days/{uuid}", response_model=ShootDayOut)
def update_shoot_day(
    uuid: str, body: ShootDayUpdate, principal: Writer, version: Version
) -> ShootDayOut:
    with transaction(write=True) as db:
        day = shoot_metadata.update_shoot_day(db, principal.actor, uuid, body, version)
        return ShootDayOut.model_validate(day)


@router.get("/projects/{uuid}/cameras", response_model=Page[CameraOut])
def list_cameras(uuid: str, _: Reader, page: Paging) -> Page[CameraOut]:
    with transaction(write=False) as db:
        rows, next_cursor = shoot_metadata.list_cameras(db, uuid, page)
        items = [CameraOut.model_validate(c) for c in rows]
    return Page[CameraOut](items=items, next_cursor=next_cursor)


@router.post("/projects/{uuid}/cameras", response_model=CameraOut, status_code=201)
def create_camera(uuid: str, body: CameraCreate, principal: Writer) -> CameraOut:
    with transaction(write=True) as db:
        camera = shoot_metadata.create_camera(db, principal.actor, uuid, body)
        return CameraOut.model_validate(camera)


@router.patch("/cameras/{uuid}", response_model=CameraOut)
def update_camera(uuid: str, body: CameraUpdate, principal: Writer, version: Version) -> CameraOut:
    with transaction(write=True) as db:
        camera = shoot_metadata.update_camera(db, principal.actor, uuid, body, version)
        return CameraOut.model_validate(camera)
