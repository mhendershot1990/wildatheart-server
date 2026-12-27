"""Sending clips to Resolve, listing, ordering and cancelling jobs (dev-docs/04 Resolve jobs)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response

from wah_server.api.deps import page_request, require
from wah_server.auth.principal import Principal
from wah_server.db.engine import transaction
from wah_server.models import ResolveJob, ResolveJobStatus
from wah_server.schemas.common import Page
from wah_server.schemas.resolve_jobs import (
    JobDetail,
    JobMove,
    JobOut,
    JobSend,
    SendResult,
    WaitingOut,
)
from wah_server.services import copy_job_resolve, resolve_jobs, resolve_queue, resolve_send
from wah_server.services.common import PageRequest, get_by_uuid
from wah_server.services.resolve_job_view import job_detail, job_out
from wah_server.services.resolve_jobs import JobFilters

router = APIRouter(tags=["resolve"])
Reader = Annotated[Principal, Depends(require("projects.read"))]
Sender = Annotated[Principal, Depends(require("resolve_jobs.send"))]
Paging = Annotated[PageRequest, Depends(page_request)]
IdempotencyKey = Annotated[str | None, Header(max_length=64)]


@router.post("/resolve-jobs", response_model=SendResult, status_code=201)
def send_jobs(
    body: JobSend, principal: Sender, response: Response, idempotency_key: IdempotencyKey = None
) -> SendResult:
    """Queue one job per shoot day. Repeating the Idempotency-Key returns the same jobs (200)."""
    with transaction(write=True) as db:
        jobs, created = resolve_send.send_jobs(db, principal, body, idempotency_key)
        if not created:
            response.status_code = 200
        return SendResult(jobs=[job_out(db, job) for job in jobs])


@router.get("/resolve-jobs", response_model=Page[JobOut])
def list_jobs(
    _: Reader,
    page: Paging,
    project: str | None = None,
    status: ResolveJobStatus | None = None,
    workstation: str | None = None,
) -> Page[JobOut]:
    with transaction(write=False) as db:
        filters = JobFilters(project, status, workstation)
        rows, next_cursor = resolve_jobs.list_jobs(db, filters, page)
        return Page[JobOut](items=[job_out(db, j) for j in rows], next_cursor=next_cursor)


@router.get("/resolve-jobs/queue", response_model=list[JobOut])
def list_queue(_: Reader, workstation: str | None = None) -> list[JobOut]:
    """Unfinished jobs in the order they run; with `workstation`, those it may run."""
    with transaction(write=False) as db:
        return [job_out(db, job) for job in resolve_queue.list_queue(db, workstation)]


@router.get("/resolve-jobs/waiting", response_model=list[WaitingOut])
def list_waiting(_: Reader) -> list[WaitingOut]:
    """Full workflows whose Resolve part waits for its own copy to be verified."""
    with transaction(write=False) as db:
        return copy_job_resolve.list_waiting(db)


@router.get("/resolve-jobs/{uuid}", response_model=JobDetail)
def get_job(uuid: str, principal: Reader) -> JobDetail:
    """With items; paths are for the calling workstation (X-WAH-Workstation)."""
    with transaction(write=False) as db:
        job = get_by_uuid(db, ResolveJob, uuid)
        return job_detail(db, job, principal.actor.workstation_id)


@router.post("/resolve-jobs/{uuid}/move", response_model=JobOut)
def move_job(uuid: str, body: JobMove, principal: Sender) -> JobOut:
    with transaction(write=True) as db:
        return job_out(db, resolve_queue.move_job(db, principal, uuid, body.before))


@router.post("/resolve-jobs/{uuid}/cancel", response_model=JobOut)
def cancel_job(uuid: str, principal: Sender) -> JobOut:
    with transaction(write=True) as db:
        return job_out(db, resolve_jobs.cancel_job(db, principal, uuid))
