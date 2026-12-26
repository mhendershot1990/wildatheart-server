"""Offload template endpoints, and previewing a copy plan (dev-docs/04 Offload templates)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.copy_preview import PlanPreview, PlanPreviewRequest
from wah_server.schemas.offload_templates import TemplateCreate, TemplateOut, TemplateUpdate
from wah_server.services import copy_preview, offload_templates

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Offloader = Annotated[Principal, Depends(require("offloads.write"))]
Manager = Annotated[Principal, Depends(require("pipeline.manage"))]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/offload-templates", response_model=list[TemplateOut])
def list_templates(_: Reader) -> list[TemplateOut]:
    with transaction(write=False) as db:
        return [TemplateOut.model_validate(t) for t in offload_templates.list_templates(db)]


@router.get("/projects/{uuid}/offload-templates", response_model=list[TemplateOut])
def list_project_templates(uuid: str, _: Reader) -> list[TemplateOut]:
    with transaction(write=False) as db:
        return [TemplateOut.model_validate(t) for t in offload_templates.templates_for(db, uuid)]


@router.post("/offload-templates", response_model=TemplateOut, status_code=201)
def create_template(body: TemplateCreate, principal: Manager) -> TemplateOut:
    with transaction(write=True) as db:
        created = offload_templates.create_template(db, principal.actor, body)
        return TemplateOut.model_validate(created)


@router.post("/projects/{uuid}/offload-templates", response_model=TemplateOut, status_code=201)
def create_project_template(uuid: str, body: TemplateCreate, principal: Manager) -> TemplateOut:
    with transaction(write=True) as db:
        created = offload_templates.create_template(db, principal.actor, body, uuid)
        return TemplateOut.model_validate(created)


@router.patch("/offload-templates/{uuid}", response_model=TemplateOut)
def update_template(
    uuid: str, body: TemplateUpdate, principal: Manager, version: Version
) -> TemplateOut:
    with transaction(write=True) as db:
        updated = offload_templates.update_template(db, principal.actor, uuid, body, version)
        return TemplateOut.model_validate(updated)


@router.post("/offload-templates/{uuid}/archive", response_model=TemplateOut)
def archive_template(uuid: str, principal: Manager, version: Version) -> TemplateOut:
    with transaction(write=True) as db:
        archived = offload_templates.archive_template(db, principal.actor, uuid, version)
        return TemplateOut.model_validate(archived)


@router.post("/projects/{uuid}/copy-plan/preview", response_model=PlanPreview)
def preview_plan(uuid: str, body: PlanPreviewRequest, principal: Offloader) -> PlanPreview:
    with transaction(write=False) as db:
        return copy_preview.preview_plan(db, principal, uuid, body)
