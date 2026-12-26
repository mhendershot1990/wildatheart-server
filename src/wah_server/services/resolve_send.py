"""Sending clips to Resolve: one queued job per shoot day (dev-docs/10 Sending clips)."""

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth import permissions
from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models import (
    AudioMatch,
    AudioSources,
    JobItemRole,
    JobRecipe,
    JobTarget,
    Project,
    ProjectDay,
    ResolveJob,
    ResolveJobItem,
    ResolveProject,
    StepType,
    User,
    Workstation,
)
from wah_server.schemas.resolve_jobs import JobSend, TargetIn
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.job_recipes import get_active_recipe
from wah_server.services.project_guard import ensure_active
from wah_server.services.resolve_audio import AudioRequest, DayAudio, is_audio, match_day
from wah_server.services.resolve_audio import video_flags as flags_for
from wah_server.services.resolve_clips import ClipInfo, by_day, require_renderable, selected_clips
from wah_server.services.resolve_projects import pick
from wah_server.services.resolve_steps import StepContext, job_steps, recipe_option


@dataclass(frozen=True)
class Target:
    kind: JobTarget
    workstation: Workstation | None = None
    user: User | None = None


@dataclass(frozen=True)
class Plan:
    """What every job of one send shares."""

    project: Project
    recipe: JobRecipe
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
    plan = _plan(db, principal, data)
    picked = selected_clips(db, plan.project, data.clips, data.rolls)
    require_renderable(picked)
    jobs: list[ResolveJob] = []
    for key, infos in by_day(picked).items():
        day = plan.project.find_day(*key)
        job = _day_job(db, plan, day, infos) if day else None
        if job is None:
            continue
        job.priority = data.priority
        job.requested_by_user_id = principal.actor.user_id
        job.requested_by_api_key_id = principal.actor.api_key_id
        job.request_key, job.request_hash = request_key, request_hash
        jobs.append(job)
    if not jobs:
        raise AppError(422, "no_video_clips", "Only audio was selected; send its video too.")
    db.flush()
    for job in jobs:
        _audit(db, principal, job)
    return jobs, True


def _plan(db: Session, principal: Principal, data: JobSend) -> Plan:
    project = get_by_uuid(db, Project, data.project)
    ensure_active(project)
    recipe = get_active_recipe(db, data.recipe)
    opened = recipe_option(recipe, StepType.OPEN_PROJECT) or {}
    reference = pick(db, project, data.resolve_project or opened.get("resolve_project"))
    sync = recipe_option(recipe, StepType.SYNC_AUDIO)
    audio = None
    if sync is not None:
        sources = data.audio_sources or AudioSources(sync["audio_sources"])
        match = AudioMatch(sync["audio_match"])
        audio = AudioRequest(sync["audio_asset_type"], match, sources, data.primary_recorder)
    return Plan(project, recipe, reference, _target(db, principal, data.target), audio)


def _target(db: Session, principal: Principal, wanted: TargetIn) -> Target:
    if wanted.kind is JobTarget.ANY_RENDER_NODE:
        return Target(wanted.kind)
    if wanted.kind is JobTarget.SESSION:
        user_uuid = wanted.user or principal.user_uuid
        if user_uuid is None:
            raise AppError(422, "user_required", "A `session` job needs a user.")
        if user_uuid != principal.user_uuid:
            permissions.check(principal, "resolve_jobs.send_others")
        user = get_by_uuid(db, User, user_uuid)
        if not user.is_active:
            raise AppError(422, "user_inactive", f"{user.username} is deactivated.")
        return Target(wanted.kind, user=user)
    station = _workstation(db, principal, wanted.workstation)
    if not station.is_render_node:
        raise AppError(
            422,
            "not_a_render_node",
            f"{station.display_name} doesn't run headless Resolve jobs (render node).",
            {"workstation": station.uuid},
        )
    return Target(wanted.kind, workstation=station)


def _workstation(db: Session, principal: Principal, uuid: str | None) -> Workstation:
    if uuid is not None:
        return get_by_uuid(db, Workstation, uuid)
    if principal.actor.workstation_id is None:
        raise AppError(422, "workstation_required", "Name a workstation or send X-WAH-Workstation.")
    return db.get_one(Workstation, principal.actor.workstation_id)


def _day_job(db: Session, plan: Plan, day: ProjectDay, infos: list[ClipInfo]) -> ResolveJob | None:
    """The job for one day, or None when the day has only audio to sync with."""
    audio = plan.audio
    video = [i for i in infos if audio is None or not is_audio(i, audio.asset_type)]
    if not video:
        return None
    matched = None if audio is None else match_day(db, (plan.project, day), infos, audio)
    context = StepContext(
        project=plan.project,
        day=day,
        resolve_project=plan.reference.key,
        audio_sources=audio.sources.value if audio else None,
        primary_recorder=matched.primary if matched else None,
    )
    job = ResolveJob(
        project=plan.project,
        project_day=day.day_number,
        unit=day.unit,
        recipe=plan.recipe,
        resolve_project=plan.reference,
        target=plan.target.kind,
        target_workstation_id=plan.target.workstation.id if plan.target.workstation else None,
        target_user_id=plan.target.user.id if plan.target.user else None,
        steps=job_steps(db, plan.recipe, context),
        audio_sources=audio.sources if audio else None,
        primary_recorder=context.primary_recorder,
    )
    job.items = _items(video, matched, timeline=_uses_timecode(plan.recipe))
    db.add(job)
    return job


def _uses_timecode(recipe: JobRecipe) -> bool:
    types = {step["type"] for step in recipe.steps}
    return bool(types & {StepType.SYNC_AUDIO, StepType.BUILD_TIMELINE})


def _items(
    video: list[ClipInfo], matched: DayAudio | None, *, timeline: bool
) -> list[ResolveJobItem]:
    audio = matched.clips if matched else []
    items = [
        ResolveJobItem(
            asset=info.clip,
            role=JobItemRole.VIDEO,
            flags=_video_flags(info, matched, timeline=timeline),
        )
        for info in video
    ]
    items += [
        ResolveJobItem(asset=info.clip, role=JobItemRole.AUDIO, recorder=info.recorder, flags=[])
        for info in audio
    ]
    return items


def _video_flags(info: ClipInfo, matched: DayAudio | None, *, timeline: bool) -> list[str]:
    if matched is not None:
        return flags_for(info.clip, matched.clips)
    if timeline and info.clip.start_tc is None:
        return ["no_timecode"]
    return []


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
        "recipe": job.recipe.key,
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
