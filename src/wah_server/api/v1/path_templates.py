"""Path template and path-resolve endpoints (dev-docs/04, dev-docs/03 Resolving paths)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import PathType
from wah_server.schemas.assets import (
    PathTemplateCreate,
    PathTemplateOut,
    PathTemplateUpdate,
    ResolveOut,
    ResolveRequest,
)
from wah_server.services import path_resolve, path_templates

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Manager = Annotated[Principal, Depends(require("pipeline.manage"))]
Writer = Annotated[Principal, Depends(require("assets.write"))]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/path-templates", response_model=list[PathTemplateOut])
def list_studio_path_templates(_: Reader) -> list[PathTemplateOut]:
    with transaction(write=False) as db:
        return [
            PathTemplateOut.model_validate(p) for p in path_templates.list_studio_path_templates(db)
        ]


@router.post("/path-templates", response_model=PathTemplateOut, status_code=201)
def create_studio_path_template(body: PathTemplateCreate, principal: Manager) -> PathTemplateOut:
    with transaction(write=True) as db:
        path_template = path_templates.create_path_template(db, principal.actor, body)
        return PathTemplateOut.model_validate(path_template)


@router.patch("/path-templates/{uuid}", response_model=PathTemplateOut)
def update_path_template(
    uuid: str, body: PathTemplateUpdate, principal: Manager, version: Version
) -> PathTemplateOut:
    with transaction(write=True) as db:
        path_template = path_templates.update_path_template(
            db, principal.actor, uuid, body, version
        )
        return PathTemplateOut.model_validate(path_template)


@router.post("/path-templates/{uuid}/archive", response_model=PathTemplateOut)
def archive_path_template(uuid: str, principal: Manager, version: Version) -> PathTemplateOut:
    with transaction(write=True) as db:
        path_template = path_templates.archive_path_template(db, principal.actor, uuid, version)
        return PathTemplateOut.model_validate(path_template)


@router.get("/projects/{uuid}/path-templates", response_model=list[PathTemplateOut])
def list_project_path_templates(
    uuid: str, _: Reader, type: PathType | None = None
) -> list[PathTemplateOut]:
    with transaction(write=False) as db:
        rows = path_templates.effective_path_templates(db, uuid, type)
        return [PathTemplateOut.model_validate(p) for p in rows]


@router.post("/projects/{uuid}/path-templates", response_model=PathTemplateOut, status_code=201)
def create_project_path_template(
    uuid: str, body: PathTemplateCreate, principal: Manager
) -> PathTemplateOut:
    with transaction(write=True) as db:
        path_template = path_templates.create_path_template(db, principal.actor, body, uuid)
        return PathTemplateOut.model_validate(path_template)


@router.post("/projects/{uuid}/paths/resolve", response_model=ResolveOut)
def resolve_path(uuid: str, body: ResolveRequest, principal: Writer) -> ResolveOut:
    with transaction(write=True) as db:
        resolved = path_resolve.resolve_path(db, principal, uuid, body)
        return ResolveOut(**vars(resolved))
