"""The Resolve worker protocol: claim, heartbeat, steps, items, outputs, complete.

Workers are the headless worker (`wah_client`, API key with `resolve:work`) and the Resolve
plugin (signed in as its user). Both send X-WAH-Workstation (dev-docs/04 Resolve jobs).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from wah_server.api.deps import require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.schemas.resolve_jobs import JobDetail, JobItemOut
from wah_server.schemas.resolve_worker import (
    ClaimRequest,
    CompleteRequest,
    ItemReport,
    LeaseOut,
    OutputOut,
    OutputRequest,
    StepReport,
)
from wah_server.services import cloud_loads, resolve_claim, resolve_worker
from wah_server.services.resolve_job_view import item_out, job_detail

router = APIRouter(tags=["resolve worker"])
Worker = Annotated[Principal, Depends(require("resolve.work"))]
StationsAdmin = Annotated[Principal, Depends(require("workstations.manage"))]


@router.post(
    "/resolve-jobs/claim",
    response_model=JobDetail,
    responses={204: {"description": "Nothing to do; poll again in 10 s."}},
)
def claim(body: ClaimRequest, principal: Worker) -> JobDetail | Response:
    """Claim the next job (lease 5 min). 409 if it can't run here (it is failed, with why)."""
    problem: AppError | None = None
    with transaction(write=True) as db:
        claimed = resolve_claim.claim_next(db, principal, body)
        problem = claimed.problem
        detail = None
        if claimed.job is not None and problem is None:
            detail = job_detail(db, claimed.job, principal.actor.workstation_id)
    if problem is not None:
        raise problem  # after the commit, so the failed job is recorded
    return detail if detail is not None else Response(status_code=204)


@router.post("/resolve-jobs/{uuid}/heartbeat", response_model=LeaseOut)
def heartbeat(uuid: str, principal: Worker) -> LeaseOut:
    """Every 60 s. 409 job_canceled means stop."""
    with transaction(write=True) as db:
        job = resolve_worker.heartbeat(db, principal, uuid)
        return LeaseOut(status=job.status, lease_expires_at=job.lease_expires_at)


@router.post("/resolve-jobs/{uuid}/steps/{index}", response_model=LeaseOut)
def report_step(uuid: str, index: int, body: StepReport, principal: Worker) -> LeaseOut:
    with transaction(write=True) as db:
        job = resolve_worker.report_step(db, principal, uuid, index, body)
        return LeaseOut(status=job.status, lease_expires_at=job.lease_expires_at)


@router.patch("/resolve-jobs/{uuid}/items/{item}", response_model=JobItemOut)
def report_item(uuid: str, item: str, body: ItemReport, principal: Worker) -> JobItemOut:
    with transaction(write=True) as db:
        reported = resolve_worker.report_item(db, principal, uuid, item, body)
        return item_out(db, reported, principal.actor.workstation_id)


@router.post("/resolve-jobs/{uuid}/outputs", response_model=OutputOut, status_code=201)
def request_output(uuid: str, body: OutputRequest, principal: Worker) -> OutputOut:
    """Where to write one render; the path and version come from the step's path template."""
    with transaction(write=True) as db:
        return resolve_worker.request_output(db, principal, uuid, body)


@router.post("/resolve-jobs/{uuid}/complete", response_model=LeaseOut)
def complete(uuid: str, body: CompleteRequest, principal: Worker) -> LeaseOut:
    with transaction(write=True) as db:
        job = resolve_worker.complete(db, principal, uuid, body)
        return LeaseOut(status=job.status, lease_expires_at=job.lease_expires_at)


@router.delete("/admin/workstations/{uuid}/cloud-loads/{resolve_project}", status_code=204)
def forget_cloud_load(uuid: str, resolve_project: str, principal: StationsAdmin) -> Response:
    """After removing a cloud project from that machine's Resolve: its next load is a first."""
    with transaction(write=True) as db:
        cloud_loads.forget_first_load(db, principal.actor, uuid, resolve_project)
    return Response(status_code=204)
