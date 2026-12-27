"""Copy job endpoints: the plan for wah-copyd, its reports, cancel and retry
(dev-docs/04 Copy jobs)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import CopyJob
from wah_server.schemas.clips import MetadataPage, MetadataResult
from wah_server.schemas.issues import RetryRequest
from wah_server.schemas.offloads import CopyJobOut, PlanPage
from wah_server.schemas.resolve_jobs import PartChange
from wah_server.schemas.transfers import TransferLogPage, TransferLogResult
from wah_server.services import (
    clip_metadata,
    copy_job_plan,
    copy_job_resolve,
    offload_actions,
    transfer_log,
)
from wah_server.services.common import get_by_uuid

router = APIRouter(prefix="/copy-jobs/{uuid}", tags=["offloads"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Writer = Annotated[Principal, Depends(require("offloads.write"))]
Sender = Annotated[Principal, Depends(require("resolve_jobs.send"))]
Reporter = Annotated[Principal, Depends(require("transfer.report"))]


@router.get("", response_model=CopyJobOut)
def get_copy_job(uuid: str, _: Reader) -> CopyJobOut:
    with transaction(write=False) as db:
        return CopyJobOut.model_validate(get_by_uuid(db, CopyJob, uuid))


@router.get("/plan", response_model=PlanPage)
def get_plan_page(uuid: str, _: Reader, page: Annotated[int, Query(ge=1)] = 1) -> PlanPage:
    with transaction(write=False) as db:
        return copy_job_plan.plan_page(db, uuid, page)


@router.post("/transfer-log", response_model=TransferLogResult)
def add_transfer_log_page(uuid: str, body: TransferLogPage, _: Reporter) -> TransferLogResult:
    with transaction(write=True) as db:
        return TransferLogResult(result=transfer_log.add_page(db, uuid, body))


@router.post("/clip-metadata", response_model=MetadataResult)
def add_metadata_page(uuid: str, body: MetadataPage, _: Reporter) -> MetadataResult:
    with transaction(write=True) as db:
        return clip_metadata.add_page(db, uuid, body)


@router.post("/cancel", response_model=CopyJobOut)
def cancel_copy_job(uuid: str, principal: Writer) -> CopyJobOut:
    with transaction(write=True) as db:
        return CopyJobOut.model_validate(offload_actions.cancel_job(db, principal.actor, uuid))


@router.post("/retry", response_model=CopyJobOut)
def retry_copy_job(uuid: str, body: RetryRequest, principal: Writer) -> CopyJobOut:
    with transaction(write=True) as db:
        job = offload_actions.retry_job(db, principal.actor, uuid, body.destination_label)
        return CopyJobOut.model_validate(job)


@router.post("/resolve", response_model=CopyJobOut)
def change_resolve_part(uuid: str, body: PartChange, principal: Sender) -> CopyJobOut:
    """A Full workflow's Resolve part: send it again after a refusal, or drop it."""
    with transaction(write=True) as db:
        job = copy_job_resolve.change_part(db, principal, uuid, send=body.send)
        return CopyJobOut.model_validate(job)
