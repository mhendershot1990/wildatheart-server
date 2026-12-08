"""Path profile and path-resolve endpoints (dev-docs/04, dev-docs/03 Resolving paths)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import ProfileApp
from wah_server.schemas.assets import (
    PathProfileCreate,
    PathProfileOut,
    PathProfileUpdate,
    ResolveOut,
    ResolveRequest,
)
from wah_server.services import path_profiles, path_resolve

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Manager = Annotated[Principal, Depends(require("pipeline.manage"))]
Writer = Annotated[Principal, Depends(require("assets.write"))]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/path-profiles", response_model=list[PathProfileOut])
def list_global_profiles(_: Reader) -> list[PathProfileOut]:
    with transaction(write=False) as db:
        return [PathProfileOut.model_validate(p) for p in path_profiles.list_global_profiles(db)]


@router.post("/path-profiles", response_model=PathProfileOut, status_code=201)
def create_global_profile(body: PathProfileCreate, principal: Manager) -> PathProfileOut:
    with transaction(write=True) as db:
        profile = path_profiles.create_profile(db, principal.actor, body)
        return PathProfileOut.model_validate(profile)


@router.patch("/path-profiles/{uuid}", response_model=PathProfileOut)
def update_profile(
    uuid: str, body: PathProfileUpdate, principal: Manager, version: Version
) -> PathProfileOut:
    with transaction(write=True) as db:
        profile = path_profiles.update_profile(db, principal.actor, uuid, body, version)
        return PathProfileOut.model_validate(profile)


@router.post("/path-profiles/{uuid}/archive", response_model=PathProfileOut)
def archive_profile(uuid: str, principal: Manager, version: Version) -> PathProfileOut:
    with transaction(write=True) as db:
        profile = path_profiles.archive_profile(db, principal.actor, uuid, version)
        return PathProfileOut.model_validate(profile)


@router.get("/projects/{uuid}/path-profiles", response_model=list[PathProfileOut])
def list_project_profiles(
    uuid: str, _: Reader, app: ProfileApp | None = None
) -> list[PathProfileOut]:
    with transaction(write=False) as db:
        rows = path_profiles.effective_profiles(db, uuid, app)
        return [PathProfileOut.model_validate(p) for p in rows]


@router.post("/projects/{uuid}/path-profiles", response_model=PathProfileOut, status_code=201)
def create_project_profile(
    uuid: str, body: PathProfileCreate, principal: Manager
) -> PathProfileOut:
    with transaction(write=True) as db:
        profile = path_profiles.create_profile(db, principal.actor, body, uuid)
        return PathProfileOut.model_validate(profile)


@router.post("/projects/{uuid}/paths/resolve", response_model=ResolveOut)
def resolve_path(uuid: str, body: ResolveRequest, principal: Writer) -> ResolveOut:
    with transaction(write=True) as db:
        resolved = path_resolve.resolve_path(db, principal, uuid, body)
        return ResolveOut(**vars(resolved))
