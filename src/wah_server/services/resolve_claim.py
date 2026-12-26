"""Claiming the next Resolve job: one atomic statement (dev-docs/03 Resolve jobs, claiming).

A headless worker claims jobs for its workstation (or any render node); a headed worker
(the plugin in an editor's open Resolve) claims `session` jobs for its signed-in user. A
worker that isn't signed in to Blackmagic Cloud never claims a cloud project's job.
"""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor, Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    JobTarget,
    ResolveJob,
    ResolveJobStatus,
    ResolveProject,
    ResolveProjectKind,
    User,
    WorkerCloudLoad,
    WorkerKind,
    Workstation,
)
from wah_server.schemas.resolve_worker import ClaimRequest
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.resolve_job_status import transition
from wah_server.services.resolve_job_view import cloud_media_path

LEASE = timedelta(minutes=5)


@dataclass(frozen=True)
class Worker:
    kind: WorkerKind
    workstation: Workstation
    user_id: int | None


@dataclass(frozen=True)
class Claimed:
    """The claimed job, or a problem found right after claiming (the job is then failed)."""

    job: ResolveJob | None
    problem: AppError | None = None


def claim_next(db: Session, principal: Principal, request: ClaimRequest) -> Claimed:
    """Claim the best queued job this worker may run, or nothing."""
    worker = _worker(db, principal, request)
    now = utcnow()
    candidate = (
        select(ResolveJob.id)
        .where(ResolveJob.status == ResolveJobStatus.QUEUED, _targets(worker))
        .order_by(ResolveJob.priority.desc(), ResolveJob.id)
        .limit(1)
    )
    if not request.cloud_ready:
        cloud = select(ResolveProject.id).where(
            ResolveProject.body["kind"].as_string() == ResolveProjectKind.CLOUD
        )
        candidate = candidate.where(ResolveJob.resolve_project_id.not_in(cloud))
    claimed_id = db.scalar(
        update(ResolveJob)
        .where(
            ResolveJob.id == candidate.scalar_subquery(),
            ResolveJob.status == ResolveJobStatus.QUEUED,
        )
        .values(
            status=ResolveJobStatus.CLAIMED,
            claimed_by_workstation_id=worker.workstation.id,
            claimed_by_user_id=worker.user_id,
            worker_kind=worker.kind,
            resolve_version=request.resolve_version,
            lease_expires_at=now + LEASE,
            attempts=ResolveJob.attempts + 1,
            updated_at=now,
        )
        .returning(ResolveJob.id)
        .execution_options(synchronize_session=False)
    )
    if claimed_id is None:
        return Claimed(None)
    job = db.get_one(ResolveJob, claimed_id)
    audit.record(db, principal.actor, "resolve_job.claim", job, _claim_change(job))
    return Claimed(job, _check_cloud_load(db, principal.actor, job))


def _worker(db: Session, principal: Principal, request: ClaimRequest) -> Worker:
    station_id = principal.actor.workstation_id
    if station_id is None:
        raise AppError(422, "workstation_required", "Workers send X-WAH-Workstation.")
    station = db.get_one(Workstation, station_id)
    if request.workstation not in {None, station.uuid}:
        raise AppError(403, "forbidden", "A worker claims for its own workstation only.")
    if request.worker_kind is WorkerKind.HEADLESS:
        if not station.is_render_node:
            raise AppError(403, "not_a_render_node", f"{station.display_name} isn't a render node.")
        return Worker(request.worker_kind, station, None)
    if principal.user_uuid is None or request.user not in {None, principal.user_uuid}:
        raise AppError(403, "forbidden", "A headed worker claims for its signed-in user only.")
    user = db.scalar(select(User).where(User.uuid == principal.user_uuid))
    return Worker(request.worker_kind, station, user.id if user else None)


def _targets(worker: Worker) -> ColumnElement[bool]:
    if worker.kind is WorkerKind.HEADED:
        return (ResolveJob.target == JobTarget.SESSION) & (
            ResolveJob.target_user_id == worker.user_id
        )
    mine = (ResolveJob.target == JobTarget.WORKSTATION) & (
        ResolveJob.target_workstation_id == worker.workstation.id
    )
    return mine | (ResolveJob.target == JobTarget.ANY_RENDER_NODE)


def _check_cloud_load(db: Session, actor: Actor, job: ResolveJob) -> AppError | None:
    """A cloud project's media path on this worker must match its first load there."""
    reference = job.resolve_project
    if reference.kind is not ResolveProjectKind.CLOUD:
        return None
    station_id = job.claimed_by_workstation_id
    wanted = cloud_media_path(db, reference, station_id)
    first = db.scalar(
        select(WorkerCloudLoad.media_path).where(
            WorkerCloudLoad.workstation_id == station_id,
            WorkerCloudLoad.resolve_project_id == reference.id,
        )
    )
    problem = _load_problem(reference, wanted, first)
    if problem is None:
        return None
    job.error = problem.message
    transition(job, ResolveJobStatus.FAILED)
    audit.record(db, actor, "resolve_job.fail", job, audit.Change(after={"error": job.error}))
    return problem


def _load_problem(
    reference: ResolveProject, wanted: str | None, first: str | None
) -> AppError | None:
    if wanted is None:
        return AppError(
            409,
            "root_not_mounted",
            f"This workstation doesn't mount the media for cloud project '{reference.key}'.",
            {"resolve_project": reference.key},
        )
    if first is None or first == wanted:
        return None
    return AppError(
        409,
        "cloud_media_path_mismatch",
        f"Resolve on this workstation first loaded cloud project '{reference.key}' with media "
        f"path {first}; this job needs {wanted}. Resolve only honours the media path on the "
        "first load: remove the project from this machine's cloud library (or fix the "
        "mount), then have an admin clear this workstation's first load.",
        {"resolve_project": reference.key, "first_load": first, "needed": wanted},
    )


def _claim_change(job: ResolveJob) -> audit.Change:
    after = {
        "status": job.status.value,
        "attempts": job.attempts,
        "worker_kind": job.worker_kind.value if job.worker_kind else None,
        "resolve_version": job.resolve_version,
    }
    return audit.Change({"status": ResolveJobStatus.QUEUED.value}, after)


def forget_cloud_load(
    db: Session, actor: Actor, workstation_uuid: str, reference_uuid: str
) -> None:
    """Forget a workstation's first load of a cloud project, after it was removed from that
    machine's Resolve, so the next load sets the media path again."""
    station = get_by_uuid(db, Workstation, workstation_uuid)
    reference = get_by_uuid(db, ResolveProject, reference_uuid)
    load = db.scalar(
        select(WorkerCloudLoad).where(
            WorkerCloudLoad.workstation_id == station.id,
            WorkerCloudLoad.resolve_project_id == reference.id,
        )
    )
    if load is None:
        return
    before = {"resolve_project": reference.key, "media_path": load.media_path}
    db.delete(load)
    db.flush()
    audit.record(db, actor, "workstation.cloud_load.forget", station, audit.Change(before=before))
