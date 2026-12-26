"""Reading and cancelling Resolve jobs (dev-docs/04 Resolve jobs)."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth import permissions
from wah_server.auth.principal import Principal
from wah_server.models import JobItemStatus, Project, ResolveJob, ResolveJobStatus, Workstation
from wah_server.services import audit
from wah_server.services.common import PageRequest, get_by_uuid, paginate
from wah_server.services.resolve_job_status import ITEM_OPEN, item_transition, transition


@dataclass(frozen=True)
class JobFilters:
    project_uuid: str | None = None
    status: ResolveJobStatus | None = None
    workstation_uuid: str | None = None  # jobs targeted at, or claimed by, a workstation


def list_jobs(
    db: Session, filters: JobFilters, page: PageRequest
) -> tuple[list[ResolveJob], str | None]:
    """Jobs newest first, by project, status and/or workstation."""
    stmt = select(ResolveJob)
    if filters.project_uuid is not None:
        project = get_by_uuid(db, Project, filters.project_uuid)
        stmt = stmt.where(ResolveJob.project_id == project.id)
    if filters.status is not None:
        stmt = stmt.where(ResolveJob.status == filters.status)
    if filters.workstation_uuid is not None:
        station = get_by_uuid(db, Workstation, filters.workstation_uuid)
        stmt = stmt.where(
            (ResolveJob.target_workstation_id == station.id)
            | (ResolveJob.claimed_by_workstation_id == station.id)
        )
    return paginate(db, stmt, ResolveJob, page)


def cancel_job(db: Session, principal: Principal, uuid: str) -> ResolveJob:
    """Cancel a job that hasn't finished; its open items are skipped. The worker learns of
    it on its next heartbeat or report (409 job_canceled) and stops."""
    job = get_by_uuid(db, ResolveJob, uuid)
    ensure_may_change(principal, job)
    before = job.status.value
    transition(job, ResolveJobStatus.CANCELED)
    for item in job.items:
        if item.status in ITEM_OPEN:
            item_transition(item, JobItemStatus.SKIPPED)
    db.flush()
    change = audit.Change({"status": before}, {"status": job.status.value})
    audit.record(db, principal.actor, "resolve_job.cancel", job, change)
    return job


def ensure_may_change(principal: Principal, job: ResolveJob) -> None:
    """Your own jobs, or anyone's for producers and admins."""
    if job.requested_by_user_id != principal.actor.user_id:
        permissions.check(principal, "resolve_jobs.send_others")
