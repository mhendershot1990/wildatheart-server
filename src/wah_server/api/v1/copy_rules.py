"""Copy rule endpoints (dev-docs/04 Asset types, path profiles and copy rules)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from wah_server.api.deps import if_match, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.schemas.copy_preview import PlanPreview, PlanPreviewRequest
from wah_server.schemas.copy_rules import CopyRuleCreate, CopyRuleOut, CopyRuleUpdate
from wah_server.services import copy_preview, copy_rules

router = APIRouter(tags=["pipeline"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Offloader = Annotated[Principal, Depends(require("offloads.write"))]
Manager = Annotated[Principal, Depends(require("pipeline.manage"))]
Version = Annotated[int | None, Depends(if_match)]


@router.get("/copy-rules", response_model=list[CopyRuleOut])
def list_global_rules(_: Reader) -> list[CopyRuleOut]:
    with transaction(write=False) as db:
        return [CopyRuleOut.model_validate(r) for r in copy_rules.list_rules(db, None)]


@router.get("/projects/{uuid}/copy-rules", response_model=list[CopyRuleOut])
def list_project_rules(uuid: str, _: Reader) -> list[CopyRuleOut]:
    with transaction(write=False) as db:
        return [CopyRuleOut.model_validate(r) for r in copy_rules.list_rules(db, uuid)]


@router.post("/copy-rules", response_model=CopyRuleOut, status_code=201)
def create_global_rule(body: CopyRuleCreate, principal: Manager) -> CopyRuleOut:
    with transaction(write=True) as db:
        return CopyRuleOut.model_validate(copy_rules.create_rule(db, principal.actor, body))


@router.post("/projects/{uuid}/copy-rules", response_model=CopyRuleOut, status_code=201)
def create_project_rule(uuid: str, body: CopyRuleCreate, principal: Manager) -> CopyRuleOut:
    with transaction(write=True) as db:
        return CopyRuleOut.model_validate(copy_rules.create_rule(db, principal.actor, body, uuid))


@router.patch("/copy-rules/{uuid}", response_model=CopyRuleOut)
def update_rule(
    uuid: str, body: CopyRuleUpdate, principal: Manager, version: Version
) -> CopyRuleOut:
    with transaction(write=True) as db:
        return CopyRuleOut.model_validate(
            copy_rules.update_rule(db, principal.actor, uuid, body, version)
        )


@router.post("/copy-rules/{uuid}/archive", response_model=CopyRuleOut)
def archive_rule(uuid: str, principal: Manager, version: Version) -> CopyRuleOut:
    with transaction(write=True) as db:
        return CopyRuleOut.model_validate(
            copy_rules.archive_rule(db, principal.actor, uuid, version)
        )


@router.post("/projects/{uuid}/copy-rules/preview", response_model=PlanPreview)
def preview_plan(uuid: str, body: PlanPreviewRequest, _: Offloader) -> PlanPreview:
    with transaction(write=False) as db:
        return copy_preview.preview_plan(db, uuid, body)
