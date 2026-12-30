"""Previewing a copy plan without saving it: what goes where, and what's still missing.

The launcher calls this before creating or committing an offload, shows the missing values,
lets the user fill them in and asks again. A small card's manifest can come inline; a big
one is uploaded once as a registering offload's manifest pages and previewed from there.
"""

from collections import Counter
from dataclasses import replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models import CopyJob, Offload, OffloadStatus, Project
from wah_server.schemas.copy_preview import PlanPreview, PlanPreviewRequest
from wah_server.services.clip_grouping import group_files
from wah_server.services.common import get_by_uuid
from wah_server.services.copy_plan import build_plan
from wah_server.services.file_types import load_file_types
from wah_server.services.offload_commit import offload_inputs
from wah_server.services.offload_jobs import waiting_files
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_conflicts import conflicting_targets
from wah_server.services.plan_exclusions import ensure_known
from wah_server.services.plan_model import Plan, PlanInputs
from wah_server.services.plan_requirements import describe_missing, describe_unplaced
from wah_server.services.plan_summary import (
    clash_summary,
    file_summary,
    folder_summary,
    job_summary,
    tag_summary,
    untagged_paths,
    waiting_summary,
)
from wah_server.services.plan_tags import ensure_known_paths, ensure_usable
from wah_server.services.project_variables import username
from wah_server.services.staged_manifest import ManifestLine, SourceFiles, read_manifest
from wah_server.services.workflows import offload_workflow
from wah_server.services.workstation_mounts import mount_path


def preview_plan(
    db: Session, principal: Principal, project_uuid: str, data: PlanPreviewRequest
) -> PlanPreview:
    """The plan a manifest would get with these values, and the values it still needs."""
    project = get_by_uuid(db, Project, project_uuid)
    offload = _offload(db, project, data.offload)
    source = _source(db, offload, data)
    sizes = {path: line.size_bytes for path, line in source.lines.items()}
    # A registered offload's own jobs have their files already.
    jobs = offload.jobs if offload and source.waiting is None else []
    user = username(db, principal)
    base = offload_inputs(offload, jobs, user) if offload else PlanInputs(None, None, None, user)
    inputs = _checked(db, project, _inputs(db, project, base, data), sizes)
    grouping = group_files(sizes, load_file_types(db))
    if source.waiting is not None:
        grouping = grouping.only(source.waiting)
    plan = build_plan(db, project, inputs, grouping)
    offload_id = _offload_id(db, project, offload, inputs.roll_name)
    preview = PlanPreview(
        roll_name=inputs.roll_name,
        card_format=grouping.card_format,
        clip_count=sum(clip.is_clip for clip in grouping.clips),
        **_totals(plan, sizes),
        jobs=job_summary(plan, sizes, inputs.workflows),
        folders=folder_summary(plan, sizes),
        tags=tag_summary(plan, sizes),
        files=file_summary(plan),
        untagged=untagged_paths(plan),
        waiting=waiting_summary(plan),
        clashes=clash_summary(plan),
        unplaced=describe_unplaced(plan),
        missing_variables=describe_missing(db, project, plan.missing),
        conflicts=conflicting_targets(db, project, offload_id, plan),
        unmounted=_unmounted(db, principal, plan),
        ready=False,
    )
    preview.ready = _is_ready(preview, rest=source.waiting is not None)
    if jobs and data.jobs is None:
        preview.ready &= _has_hand_job_if_needed(preview, jobs)
    return preview


def _checked(
    db: Session, project: Project, inputs: PlanInputs, sizes: dict[str, int]
) -> PlanInputs:
    """The inputs, if what they name exists."""
    ensure_known(inputs.excluded, sizes)
    ensure_known_paths(inputs.tags, sizes)
    ensure_usable(db, project, inputs.tags, inputs.copy_rows)
    return inputs


def _unmounted(db: Session, principal: Principal, plan: Plan) -> list[str]:
    station_id = principal.actor.workstation_id
    if station_id is None:
        return []
    takes = (take for file in plan.files() for take in file.decision.takes)
    roots = {place.path_template.storage_root for take in takes for place in take.places}
    return sorted(root.label for root in roots if mount_path(db, station_id, root) is None)


def _totals(plan: Plan, sizes: dict[str, int]) -> dict[str, Any]:
    files = list(plan.files())
    return {
        "file_count": len(files),
        "bytes": sum(sizes[file.path] for file in files),
        "files_by_plan_state": dict(Counter(file.decision.state for file in files)),
    }


def _is_ready(plan: PlanPreview, *, rest: bool) -> bool:
    """Whether a commit with exactly these jobs would succeed; `rest`: of an offload's files."""
    only_skips = rest and not plan.waiting
    stuck = plan.missing_variables or plan.conflicts or plan.untagged or plan.unplaced
    all_have_files = all(job.file_count for job in plan.jobs) and bool(plan.jobs or only_skips)
    return all_have_files and not (stuck or plan.clashes)


def _has_hand_job_if_needed(plan: PlanPreview, jobs: list[CopyJob]) -> bool:
    """The offload has a job for files placed by hand just when there are any."""
    by_hand = any(job.workflow is None for job in plan.jobs)
    return by_hand == any(job.workflow is None for job in jobs)


def _offload(db: Session, project: Project, uuid: str | None) -> Offload | None:
    if uuid is None:
        return None
    offload = get_by_uuid(db, Offload, uuid)
    if offload.project_id != project.id:
        raise AppError(422, "wrong_project", "That offload belongs to another project.")
    return offload


def _source(db: Session, offload: Offload | None, data: PlanPreviewRequest) -> SourceFiles:
    """The files sent, the pages uploaded so far, or a registered offload's waiting files."""
    if offload is None:
        lines = data.lines or []
        return SourceFiles({line.path: ManifestLine(line.path, line.size, None) for line in lines})
    if offload.status is OffloadStatus.REGISTERING:
        return SourceFiles(read_manifest(db, offload))
    return waiting_files(db, offload)


def _inputs(
    db: Session, project: Project, base: PlanInputs, data: PlanPreviewRequest
) -> PlanInputs:
    """The offload's own values (if any), with whatever the request proposes instead."""
    sent = data.model_fields_set
    changes: dict[str, object] = {}
    if data.jobs is not None:
        named = [job.workflow for job in data.jobs if job.workflow]
        picked = [offload_workflow(db, project, uuid) for uuid in named]
        changes["workflows"] = {w.uuid: w.data for w in picked}
        changes["drive_paths"] = {job.workflow: tuple(job.drive_paths) for job in data.jobs}
    if "roll_name" in sent:
        changes["roll_name"] = data.roll_name
    if "camera_uuid" in sent:
        changes["camera"] = CAMERAS.in_project(db, project, data.camera_uuid)
    if "shoot_day_uuid" in sent:
        changes["day"] = DAYS.in_project(db, project, data.shoot_day_uuid)
    if data.copy_rows is not None:
        changes["copy_rows"] = tuple(data.copy_rows)
    if data.exclude is not None:
        changes["excluded"] = frozenset(data.exclude)
    if data.tags is not None:
        changes["tags"] = data.tags
    return replace(base, **changes)


def _offload_id(
    db: Session, project: Project, offload: Offload | None, roll_name: str | None
) -> int | None:
    """The card whose own files don't count as conflicts (a re-offload replaces them)."""
    if offload is not None:
        return offload.id
    if roll_name is None:
        return None
    known = select(Offload.id).where(Offload.project_id == project.id, Offload.name == roll_name)
    return db.scalar(known)
