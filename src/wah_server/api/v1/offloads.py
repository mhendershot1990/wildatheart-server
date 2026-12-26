"""Offload registration and plan endpoints (dev-docs/04 Offloads)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import Offload
from wah_server.schemas.offloads import (
    CommitOut,
    ManifestCommit,
    ManifestPage,
    OffloadOut,
    OffloadStart,
    OffloadUpdate,
    PlanPage,
)
from wah_server.schemas.transfers import TransferLogPage, TransferLogResult
from wah_server.services import (
    offload_commit,
    offload_edit,
    offload_register,
    staged_manifest,
    transfer_log,
)
from wah_server.services.common import get_by_uuid

router = APIRouter(tags=["offloads"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Writer = Annotated[Principal, Depends(require("offloads.write"))]
Reporter = Annotated[Principal, Depends(require("transfer.report"))]


@router.post("/offloads", response_model=OffloadOut, status_code=201)
def start_offload(body: OffloadStart, principal: Writer) -> OffloadOut:
    with transaction(write=True) as db:
        return OffloadOut.model_validate(offload_register.start_offload(db, principal, body))


@router.get("/offloads/{uuid}", response_model=OffloadOut)
def get_offload(uuid: str, _: Reader) -> OffloadOut:
    with transaction(write=False) as db:
        return OffloadOut.model_validate(get_by_uuid(db, Offload, uuid))


@router.patch("/offloads/{uuid}", response_model=OffloadOut)
def update_offload(uuid: str, body: OffloadUpdate, principal: Writer) -> OffloadOut:
    with transaction(write=True) as db:
        return OffloadOut.model_validate(offload_edit.update_offload(db, principal, uuid, body))


@router.post("/offloads/{uuid}/manifest")
def add_manifest_page(uuid: str, body: ManifestPage, _: Writer) -> dict[str, int]:
    with transaction(write=True) as db:
        return {"staged": staged_manifest.add_manifest_page(db, uuid, body)}


@router.post("/offloads/{uuid}/manifest/commit", response_model=CommitOut)
def commit_manifest(uuid: str, body: ManifestCommit, principal: Writer) -> CommitOut:
    with transaction(write=True) as db:
        done = offload_commit.commit_manifest(db, principal, uuid, body)
        return CommitOut(
            offload=OffloadOut.model_validate(done.offload),
            card_format=done.card_format,
            clip_count=done.clip_count,
            files_by_plan_state=dict(done.by_state),
            plan_pages=done.plan_pages,
        )


@router.get("/offloads/{uuid}/plan", response_model=PlanPage)
def get_plan_page(uuid: str, _: Reader, page: Annotated[int, Query(ge=1)] = 1) -> PlanPage:
    with transaction(write=False) as db:
        return offload_commit.plan_page(db, uuid, page)


@router.post("/offloads/{uuid}/transfer-log", response_model=TransferLogResult)
def add_transfer_log_page(uuid: str, body: TransferLogPage, _: Reporter) -> TransferLogResult:
    with transaction(write=True) as db:
        return TransferLogResult(result=transfer_log.add_page(db, uuid, body))
