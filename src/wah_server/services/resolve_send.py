"""Sending clips to Resolve: one queued job per shoot day (dev-docs/10 Sending clips)."""

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models import (
    PathType,
    Project,
    ProjectDay,
    RenderPer,
    ResolveJob,
    ResolveProject,
    Workflow,
)
from wah_server.models.config_bodies.resolve_steps import (
    OpenProjectStep,
    RenderStep,
    ResolveStep,
    SyncAudioStep,
)
from wah_server.schemas.resolve_jobs import JobSend, JobSetup
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.path_templates import effective_path_template
from wah_server.services.project_guard import ensure_active
from wah_server.services.resolve_audio import AudioRequest, match_day
from wah_server.services.resolve_clips import ClipInfo, by_day, require_renderable, selected_clips
from wah_server.services.resolve_items import choose, job_items
from wah_server.services.resolve_projects import pick
from wah_server.services.resolve_queue import next_position
from wah_server.services.resolve_steps import StepContext, find_step, job_steps
from wah_server.services.resolve_targets import Target, pick_target
from wah_server.services.workflow_steps import ensure_known
from wah_server.services.workflows import resolve_workflow


@dataclass(frozen=True)
class Plan:
    """What every job of one send shares."""

    project: Project
    workflow: Workflow | None  # None: steps picked by hand
    steps: list[ResolveStep]
    reference: ResolveProject
    target: Target
    audio: AudioRequest | None


def send_jobs(
    db: Session, principal: Principal, data: JobSend, request_key: str | None
) -> tuple[list[ResolveJob], bool]:
    """Validate and queue one job per day; a repeated Idempotency-Key returns the same jobs."""
    request_hash = _body_hash(data)
    if request_key is not None:
        earlier = _earlier_jobs(db, principal, request_key, request_hash)
        if earlier:
            return earlier, False
    plan = plan_send(db, principal, data)
    jobs = _day_jobs(db, plan, _picked(db, plan, data))
    for position, job in enumerate(jobs, start=next_position(db)):
        job.queue_position = position
        job.requested_by_user_id = principal.actor.user_id
        job.requested_by_api_key_id = principal.actor.api_key_id
        job.request_key, job.request_hash = request_key, request_hash
        db.add(job)
    db.flush()
    for job in jobs:
        _audit(db, principal, job)
    return jobs, True


def plan_send(db: Session, principal: Principal, data: JobSetup) -> Plan:
    """What the jobs will share; refuses a send that can't work whatever the clips are."""
    project = get_by_uuid(db, Project, data.project)
    ensure_active(project)
    workflow = resolve_workflow(db, project, data.workflow) if data.workflow else None
    steps = data.steps or (workflow.resolve_steps if workflow else [])
    ensure_known(db, None, steps)
    for step in steps:
        if isinstance(step, RenderStep):
            _ensure_render_path(db, project, step.path_template)
    opened = find_step(steps, OpenProjectStep)
    wanted = data.resolve_project or (opened and opened.resolve_project)
    reference = pick(db, principal.actor, project, wanted)
    sync = find_step(steps, SyncAudioStep)
    audio = None
    if sync is not None:
        sources = data.audio_sources or sync.audio_sources
        audio = AudioRequest(sync.match, sync.audio_from, sources, data.primary_recorder)
    target = pick_target(db, principal, data.target)
    return Plan(project, workflow, list(steps), reference, target, audio)


def _picked(db: Session, plan: Plan, data: JobSend) -> list[ClipInfo]:
    """The selected clips the workflow takes."""
    selected = selected_clips(db, plan.project, data.clips, data.rolls)
    only = plan.workflow.filter if plan.workflow else None
    picked = [info for info in selected if info.fits(only)]
    require_renderable(picked)
    return picked


def _day_jobs(db: Session, plan: Plan, picked: list[ClipInfo]) -> list[ResolveJob]:
    found = [
        _day_job(db, plan, day, infos)
        for key, infos in by_day(picked).items()
        if (day := plan.project.find_day(*key))
    ]
    jobs = [job for job in found if job is not None]
    if not jobs:
        raise AppError(
            422,
            "nothing_to_do",
            "None of the clips you selected fit these steps. Syncing and rendering clips need "
            "video.",
        )
    _ensure_renders_have_clips(plan.steps, jobs)
    return jobs


def _ensure_renders_have_clips(steps: list[ResolveStep], jobs: list[ResolveJob]) -> None:
    """A per-clip render that matches nothing is a mistake, not a job that quietly does less."""
    used = {index for job in jobs for item in job.items for index in item.steps}
    for index, step in enumerate(steps):
        if isinstance(step, RenderStep) and step.per is RenderPer.CLIP and index not in used:
            message = f"No clip you selected matches the render with preset '{step.preset}'."
            raise AppError(422, "nothing_to_render", message, {"step": index})


def _ensure_render_path(db: Session, project: Project, key: str) -> None:
    """The project's own path template, if it has one, must also be for renders."""
    if effective_path_template(db, project, key).type is not PathType.RENDER:
        raise AppError(422, "wrong_path_type", f"'{key}' must be a path of type render.")


def _day_job(db: Session, plan: Plan, day: ProjectDay, infos: list[ClipInfo]) -> ResolveJob | None:
    """The job for one day, or None when its clips don't fit the steps."""
    audio = plan.audio
    if audio is not None and all(info.is_audio or info.fits(audio.match) for info in infos):
        return None  # only audio: nothing to sync it with
    matched = match_day(db, (plan.project, day), infos, audio) if audio else None
    items = job_items(plan.steps, choose(plan.steps, infos, matched))
    if not items:
        return None
    context = StepContext(
        project=plan.project,
        day=day,
        resolve_project=plan.reference.key,
        audio_sources=audio.sources.value if audio else None,
        primary_recorder=matched.primary if matched else None,
    )
    return ResolveJob(
        project=plan.project,
        project_day=day.day_number,
        unit=day.unit,
        workflow=plan.workflow,
        resolve_project=plan.reference,
        target=plan.target.kind,
        target_workstation_id=plan.target.workstation.id if plan.target.workstation else None,
        target_user_id=plan.target.user.id if plan.target.user else None,
        steps=job_steps(db, plan.steps, context),
        audio_sources=audio.sources if audio else None,
        primary_recorder=context.primary_recorder,
        items=items,
    )


def _earlier_jobs(
    db: Session, principal: Principal, key: str, request_hash: str
) -> list[ResolveJob]:
    actor = principal.actor
    stmt = select(ResolveJob).where(ResolveJob.request_key == key)
    if actor.user_id is not None:
        stmt = stmt.where(ResolveJob.requested_by_user_id == actor.user_id)
    else:
        stmt = stmt.where(ResolveJob.requested_by_api_key_id == actor.api_key_id)
    jobs = list(db.scalars(stmt.order_by(ResolveJob.id)).unique())
    if jobs and jobs[0].request_hash != request_hash:
        raise AppError(
            422, "idempotency_key_reused", "This Idempotency-Key was used for another request."
        )
    return jobs


def _audit(db: Session, principal: Principal, job: ResolveJob) -> None:
    after = {
        "workflow": job.workflow.key if job.workflow else None,
        "shoot_day": job.project_day,
        "resolve_project": job.resolve_project.key,
        "target": job.target.value,
        "items": len(job.items),
        "audio_sources": job.audio_sources.value if job.audio_sources else None,
    }
    audit.record(db, principal.actor, "resolve_job.create", job, audit.Change(after=after))


def _body_hash(data: JobSend) -> str:
    """Stable hash of a send request, to tell an Idempotency-Key replay from a reuse."""
    text = json.dumps(data.model_dump(mode="json"), sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()
