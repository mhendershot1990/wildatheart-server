"""A Full workflow's Resolve part: it waits until its own copy is verified (dev-docs/14)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth import permissions
from wah_server.auth.principal import Actor, Principal
from wah_server.errors import AppError
from wah_server.models import (
    Asset,
    AssetFile,
    CopyJob,
    Offload,
    OffloadStatus,
    PlanState,
    ResolvePart,
    User,
    VerifyMode,
    WorkflowKind,
)
from wah_server.models.media import is_clip
from wah_server.schemas.resolve_jobs import (
    MAX_CLIPS,
    JobSend,
    JobSetup,
    SendOptions,
    WaitingOut,
)
from wah_server.services import audit, event_feed
from wah_server.services.common import get_by_uuid
from wah_server.services.job_files import in_job
from wah_server.services.resolve_send import plan_send, send_jobs

SENDER = Actor.system("resolve-part")


def ask_resolve(db: Session, principal: Principal, job: CopyJob, options: SendOptions) -> None:
    """Send the job's clips to Resolve after the copy; what can't work is refused now."""
    workflow = job.workflow
    if workflow is None or workflow.kind is not WorkflowKind.FULL:
        raise AppError(
            422, "wrong_workflow_kind", f"'{job.label}' has no Copy and Resolve steps together."
        )
    if job.verify_mode is VerifyMode.NONE or not job.to_locations:
        raise AppError(
            422,
            "verified_copy_needed",
            f"'{job.label}' goes on to Resolve, so it needs a verified copy on the locations.",
        )
    permissions.check(principal, "resolve_jobs.send")
    project = job.offload.project
    setup = JobSetup(project=project.uuid, workflow=workflow.uuid, **options.model_dump())
    plan_send(db, principal, setup)
    job.resolve_options = options.model_dump(mode="json")
    job.resolve_user_id = principal.actor.user_id
    job.resolve_part = ResolvePart.WAITING


def send_part(db: Session, job: CopyJob) -> None:
    """Send it, once. If that is refused the copy stays good, and the job says why."""
    try:
        with db.begin_nested():
            _send(db, job)
        job.resolve_part = ResolvePart.SENT
    except AppError as error:
        job.resolve_part = ResolvePart.NOT_SENT
        job.resolve_error = error.message[:1000]
        change = audit.Change(after={"error": job.resolve_error})
        audit.record(db, SENDER, "copy_job.resolve_not_sent", job, change)
    event_feed.offload_changed(job.offload)


def change_part(db: Session, principal: Principal, uuid: str, *, send: bool) -> CopyJob:
    """Send a refused part again, now for the caller, or drop a part that wasn't sent."""
    job = get_by_uuid(db, CopyJob, uuid)
    if not job.is_current or job.resolve_part not in {ResolvePart.WAITING, ResolvePart.NOT_SENT}:
        raise AppError(409, "no_resolve_part", "Nothing of this copy still has to go to Resolve.")
    job.resolve_part = ResolvePart.WAITING if send else None
    job.resolve_user_id = principal.actor.user_id
    job.resolve_error = None
    change = audit.Change(after={"send": send})
    audit.record(db, principal.actor, "copy_job.resolve", job, change)
    event_feed.offload_changed(job.offload)
    return job


def list_waiting(db: Session) -> list[WaitingOut]:
    """What will join the Resolve queue, oldest first."""
    stmt = (
        select(CopyJob)
        .join(Offload)
        .where(CopyJob.resolve_part == ResolvePart.WAITING, CopyJob.attempt == Offload.attempt)
        .where(CopyJob.status != OffloadStatus.REGISTERING)
    )
    return [
        WaitingOut(
            copy_job_uuid=job.uuid,
            offload_uuid=job.offload.uuid,
            roll=job.offload.name,
            project_uuid=job.offload.project.uuid,
            project_code=job.offload.project.code,
            workflow_label=job.label,
        )
        for job in db.scalars(stmt.order_by(CopyJob.id))
    ]


def _send(db: Session, job: CopyJob) -> None:
    principal = _requester(db, job)
    permissions.check(principal, "resolve_jobs.send")
    clips = _clips(db, job)
    if not 0 < len(clips) <= MAX_CLIPS:
        message = f"Resolve takes 1 to {MAX_CLIPS} clips at a time; this copy has {len(clips)}."
        raise AppError(422, "wrong_clip_count", message)
    options = SendOptions.model_validate(job.resolve_options)
    data = JobSend(
        project=job.offload.project.uuid,
        workflow=job.workflow_uuid,
        clips=clips,
        **options.model_dump(),
    )
    send_jobs(db, principal, data, job.uuid)


def _requester(db: Session, job: CopyJob) -> Principal:
    """Whoever asked for it, on the offload's workstation."""
    user = db.get_one(User, job.resolve_user_id)
    if not user.is_active:
        raise AppError(422, "user_inactive", f"{user.username} is deactivated.")
    actor = Actor(
        label=f"user:{user.username}",
        user_id=user.id,
        workstation_id=job.offload.workstation_id,
    )
    return Principal(actor=actor, user_uuid=user.uuid, role=user.role)


def _clips(db: Session, job: CopyJob) -> list[str]:
    taken = select(AssetFile.asset_id).where(in_job(job), AssetFile.plan_state == PlanState.PLANNED)
    return list(db.scalars(select(Asset.uuid).where(Asset.id.in_(taken), is_clip())))
