"""A worker running its claimed job: heartbeat, step and item reports, complete.

Only the claiming workstation may report. Status changes are audited; heartbeats and
progress numbers are not (they would flood the log).
"""

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from wah_server.auth.principal import Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    JobItemStatus,
    ResolveJob,
    ResolveJobItem,
    ResolveJobStatus,
    ResolveProjectKind,
    StepStatus,
    StepType,
    WorkerCloudLoad,
)
from wah_server.schemas.resolve_worker import (
    CompleteRequest,
    ItemReport,
    OutputOut,
    OutputRequest,
    StepReport,
)
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.resolve_claim import LEASE
from wah_server.services.resolve_job_status import (
    ACTIVE,
    ITEM_OPEN,
    item_transition,
    step_transition,
    transition,
)
from wah_server.services.resolve_job_view import cloud_media_path
from wah_server.services.resolve_outputs import finish_outputs, reserve_output


def claimed_job(db: Session, principal: Principal, uuid: str) -> ResolveJob:
    """The caller's running job; 409 job_canceled / job_not_active, 403 for other workers."""
    job = get_by_uuid(db, ResolveJob, uuid)
    if job.claimed_by_workstation_id != principal.actor.workstation_id:
        raise AppError(403, "not_your_job", "This job was claimed by another worker.")
    if job.status is ResolveJobStatus.CANCELED:
        raise AppError(409, "job_canceled", "The job was canceled; stop working on it.")
    if job.status not in ACTIVE:
        raise AppError(409, "job_not_active", f"The job is {job.status.value}.")
    return job


def heartbeat(db: Session, principal: Principal, uuid: str) -> ResolveJob:
    """Extend the lease by 5 minutes; the first heartbeat marks the job running."""
    job = claimed_job(db, principal, uuid)
    _keep_alive(db, principal, job)
    return job


def report_step(
    db: Session, principal: Principal, uuid: str, index: int, report: StepReport
) -> ResolveJob:
    """A step started, finished, failed or was skipped; timeline renders bring outputs."""
    job = claimed_job(db, principal, uuid)
    _keep_alive(db, principal, job)
    if not 0 <= index < len(job.steps):
        raise AppError(404, "not_found", f"The job has no step {index}.")
    step = job.steps[index]
    step_transition(step, StepStatus(report.status))
    step["message"] = report.message
    job.current_step = index
    flag_modified(job, "steps")
    if report.status == StepStatus.COMPLETED and step["type"] == StepType.OPEN_PROJECT:
        _record_cloud_load(db, job)
    finish_outputs(db, principal, job, report.outputs, None)
    if report.status in {StepStatus.COMPLETED, StepStatus.FAILED}:
        change = audit.Change(after={"step": index, "type": step["type"], "status": report.status})
        audit.record(db, principal.actor, "resolve_job.step", job, change)
    return job


def report_item(
    db: Session, principal: Principal, uuid: str, item_uuid: str, report: ItemReport
) -> ResolveJobItem:
    """Progress, flags, completion (with outputs) or failure of one clip."""
    job = claimed_job(db, principal, uuid)
    _keep_alive(db, principal, job)
    item = db.scalar(
        select(ResolveJobItem).where(
            ResolveJobItem.uuid == item_uuid, ResolveJobItem.job_id == job.id
        )
    )
    if item is None:
        raise AppError(404, "not_found", "No such item in this job.")
    item.progress = report.progress if report.progress is not None else item.progress
    item.flags = sorted(set(item.flags) | set(report.flags))
    item.error = report.error or item.error
    finish_outputs(db, principal, job, report.outputs, item)
    if report.status is not None and item_transition(item, JobItemStatus(report.status)):
        change = audit.Change(after={"item": item.uuid, "status": report.status})
        audit.record(db, principal.actor, "resolve_job.item", job, change)
    return item


def request_output(
    db: Session, principal: Principal, uuid: str, request: OutputRequest
) -> OutputOut:
    """Where to write one render of the caller's job (reserved as a project asset)."""
    job = claimed_job(db, principal, uuid)
    _keep_alive(db, principal, job)
    return reserve_output(db, principal, job, request)


def complete(db: Session, principal: Principal, uuid: str, report: CompleteRequest) -> ResolveJob:
    """Finish the job: failed (with an error), or completed — with errors if any item or
    step failed. Items the worker never finished are marked failed."""
    job = claimed_job(db, principal, uuid)
    _keep_alive(db, principal, job)
    for item in job.items:
        if item.status in ITEM_OPEN:
            item.error = item.error or "not finished by the worker"
            item_transition(item, JobItemStatus.FAILED)
    job.error = report.error
    if report.error:
        transition(job, ResolveJobStatus.FAILED)
    elif _anything_failed(job):
        transition(job, ResolveJobStatus.COMPLETED_WITH_ERRORS)
    else:
        transition(job, ResolveJobStatus.COMPLETED)
    change = audit.Change(after={"status": job.status.value, "error": job.error})
    audit.record(db, principal.actor, "resolve_job.complete", job, change)
    return job


def _keep_alive(db: Session, principal: Principal, job: ResolveJob) -> None:
    job.lease_expires_at = utcnow() + LEASE
    if transition(job, ResolveJobStatus.RUNNING):
        change = audit.Change({"status": "claimed"}, {"status": "running"})
        audit.record(db, principal.actor, "resolve_job.start", job, change)


def _anything_failed(job: ResolveJob) -> bool:
    items = any(item.status is JobItemStatus.FAILED for item in job.items)
    return items or any(step["status"] == StepStatus.FAILED for step in job.steps)


def _record_cloud_load(db: Session, job: ResolveJob) -> None:
    """Remember the media path of a workstation's first load of a cloud project."""
    reference = job.resolve_project
    station_id = job.claimed_by_workstation_id
    if reference.kind is not ResolveProjectKind.CLOUD or station_id is None:
        return
    known = select(WorkerCloudLoad.id).where(
        WorkerCloudLoad.workstation_id == station_id,
        WorkerCloudLoad.resolve_project_id == reference.id,
    )
    media_path = cloud_media_path(db, reference, station_id)
    if db.scalar(known) is not None or media_path is None:
        return
    db.add(
        WorkerCloudLoad(
            workstation_id=station_id,
            resolve_project_id=reference.id,
            media_path=media_path,
            job_id=job.id,
        )
    )
