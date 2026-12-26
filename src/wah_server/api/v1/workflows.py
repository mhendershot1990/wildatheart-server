"""Workflow endpoints, and previewing a copy plan (dev-docs/04 Workflows)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.copy_preview import PlanPreview, PlanPreviewRequest
from wah_server.schemas.workflows import WorkflowCreate, WorkflowOut, WorkflowUpdate
from wah_server.services import copy_preview, workflows

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Offloader = Annotated[Principal, Depends(require("offloads.write"))]
Manager = Annotated[Principal, Depends(require("pipeline.manage"))]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/workflows", response_model=list[WorkflowOut])
def list_workflows(_: Reader) -> list[WorkflowOut]:
    with transaction(write=False) as db:
        return [WorkflowOut.model_validate(t) for t in workflows.list_workflows(db)]


@router.get("/projects/{uuid}/workflows", response_model=list[WorkflowOut])
def list_project_workflows(uuid: str, _: Reader) -> list[WorkflowOut]:
    with transaction(write=False) as db:
        return [WorkflowOut.model_validate(t) for t in workflows.workflows_for(db, uuid)]


@router.post("/workflows", response_model=WorkflowOut, status_code=201)
def create_workflow(body: WorkflowCreate, principal: Manager) -> WorkflowOut:
    with transaction(write=True) as db:
        created = workflows.create_workflow(db, principal.actor, body)
        return WorkflowOut.model_validate(created)


@router.post("/projects/{uuid}/workflows", response_model=WorkflowOut, status_code=201)
def create_project_workflow(uuid: str, body: WorkflowCreate, principal: Manager) -> WorkflowOut:
    with transaction(write=True) as db:
        created = workflows.create_workflow(db, principal.actor, body, uuid)
        return WorkflowOut.model_validate(created)


@router.patch("/workflows/{uuid}", response_model=WorkflowOut)
def update_workflow(
    uuid: str, body: WorkflowUpdate, principal: Manager, version: Version
) -> WorkflowOut:
    with transaction(write=True) as db:
        updated = workflows.update_workflow(db, principal.actor, uuid, body, version)
        return WorkflowOut.model_validate(updated)


@router.post("/workflows/{uuid}/archive", response_model=WorkflowOut)
def archive_workflow(uuid: str, principal: Manager, version: Version) -> WorkflowOut:
    with transaction(write=True) as db:
        archived = workflows.archive_workflow(db, principal.actor, uuid, version)
        return WorkflowOut.model_validate(archived)


@router.post("/projects/{uuid}/copy-plan/preview", response_model=PlanPreview)
def preview_plan(uuid: str, body: PlanPreviewRequest, principal: Offloader) -> PlanPreview:
    with transaction(write=False) as db:
        return copy_preview.preview_plan(db, principal, uuid, body)
