"""Committing a manifest: group, plan, write clips and files (dev-docs/03 §2)."""

from collections import Counter
from dataclasses import dataclass
from typing import cast

from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    AssetFile,
    CardFormat,
    CopyJob,
    CopyStatus,
    Offload,
    OffloadStatus,
    PlanState,
)
from wah_server.models.config_bodies import WorkflowBody
from wah_server.models.config_bodies.workflows import CopyRow
from wah_server.schemas.offloads import JobsAdded, ManifestCommit, OffloadUpdate
from wah_server.schemas.tags import FileTag
from wah_server.services import audit
from wah_server.services.clip_grouping import group_files
from wah_server.services.copy_job_plan import page_count
from wah_server.services.copy_job_setup import add_locations, give_files
from wah_server.services.copy_job_status import transition
from wah_server.services.copy_plan import build_plan
from wah_server.services.file_status import recompute_assets
from wah_server.services.file_types import load_file_types
from wah_server.services.media_writer import write_plan
from wah_server.services.offload_status import recompute_card
from wah_server.services.plan_conflicts import refuse_conflicts
from wah_server.services.plan_exclusions import ensure_known
from wah_server.services.plan_model import PlanInputs
from wah_server.services.plan_requirements import refuse_incomplete
from wah_server.services.plan_tags import ensure_known_paths, ensure_usable, stored
from wah_server.services.project_variables import username
from wah_server.services.staged_manifest import (
    ManifestLine,
    SourceFiles,
    count_pages,
    discard_manifest,
    get_registering,
    read_manifest,
)
from wah_server.services.verified_copies import restore_verified


@dataclass(frozen=True)
class Committed:
    offload: Offload
    card_format: str
    clip_count: int
    by_state: Counter[PlanState]
    plan_pages: int


def commit_manifest(
    db: Session, principal: Principal, uuid: str, data: ManifestCommit
) -> Committed:
    """Group the staged manifest into clips, build the copy plan and register every file."""
    offload = get_registering(db, uuid)
    manifest = read_manifest(db, offload)
    _check_totals(db, offload, manifest, data)
    offload.committed_at = utcnow()
    done = register_plan(db, principal, offload, offload.jobs, SourceFiles(manifest))
    discard_manifest(db, offload)
    counts = {state.value: n for state, n in done.by_state.items()}
    after = {"card_format": done.card_format, "clips": done.clip_count, "files": counts}
    audit.record(db, principal.actor, "offload.register", offload, audit.Change(after=after))
    return done


def register_plan(
    db: Session,
    principal: Principal,
    offload: Offload,
    jobs: list[CopyJob],
    source: SourceFiles,
) -> Committed:
    """Plan the source's files with these jobs, register them, and release the jobs."""
    manifest = source.lines
    inputs = offload_inputs(offload, jobs, username(db, principal))
    ensure_known(offload.excluded_paths, manifest)
    ensure_known_paths(inputs.tags, manifest)
    ensure_usable(db, offload.project, inputs.tags, inputs.copy_rows)
    grouping = group_files(manifest, load_file_types(db))
    offload.card_format = CardFormat(grouping.card_format)
    if source.waiting is not None:
        grouping = grouping.only(source.waiting)
    plan = build_plan(db, offload.project, inputs, grouping)
    refuse_incomplete(db, offload.project, plan)
    refuse_conflicts(db, offload.project, offload.id, plan)
    takes = give_files(jobs, plan, {path: line.size_bytes for path, line in manifest.items()})
    add_locations(db, offload, jobs, plan)
    by_state = write_plan(db, offload, plan, manifest, takes)
    # A file nobody took this time is as safe as its earlier copies made it.
    restore_verified(db, offload, AssetFile.copy_status == CopyStatus.WAITING, secured_only=True)
    for job in jobs:
        job.committed_at = utcnow()
        transition(job, OffloadStatus.PENDING)
    recompute_assets(db, offload)
    recompute_card(db, offload)
    return Committed(
        offload=offload,
        card_format=offload.card_format,
        clip_count=sum(planned.group.is_clip for planned in plan.clips),
        by_state=by_state,
        plan_pages=page_count(db, offload),
    )


def offload_inputs(offload: Offload, jobs: list[CopyJob], user: str) -> PlanInputs:
    """What the offload and these copy jobs say about the plan."""
    return PlanInputs(
        roll_name=offload.name,
        camera=offload.camera,
        day=offload.day,
        user=user,
        workflows={
            job.workflow.uuid: cast(WorkflowBody, job.workflow.data) for job in jobs if job.workflow
        },
        copy_rows=read_copy_rows(offload),
        excluded=frozenset(offload.excluded_paths),
        tags=read_tags(offload),
        drive_paths={job.workflow_uuid: _drive_paths(job) for job in jobs},
    )


def _drive_paths(job: CopyJob) -> tuple[str, ...]:
    picked = [d.path_template_key for d in job.destinations if d.path_template_key]
    return tuple(dict.fromkeys(picked))


def apply_choices(offload: Offload, data: OffloadUpdate | JobsAdded) -> None:
    """Replace the copy rows, exclusions and tags that were sent."""
    if data.copy_rows is not None:
        offload.copy_rows = [row.model_dump(mode="json") for row in data.copy_rows]
    if data.exclude is not None:
        offload.excluded_paths = data.exclude
    if data.tags is not None:
        offload.tags = stored(data.tags)


def read_tags(offload: Offload) -> dict[str, FileTag]:
    """The user's tags saved with the offload."""
    return {path: FileTag.model_validate(tag) for path, tag in offload.tags.items()}


def read_copy_rows(offload: Offload) -> tuple[CopyRow, ...]:
    """The user's own copy rows saved with the offload."""
    return tuple(CopyRow.model_validate(row) for row in offload.copy_rows)


def _check_totals(
    db: Session, offload: Offload, manifest: dict[str, ManifestLine], data: ManifestCommit
) -> None:
    """The staged manifest must be exactly what the launcher says it sent."""
    pages, files = count_pages(db, offload), len(manifest)
    size = sum(line.size_bytes for line in manifest.values())
    if (pages, files, size) != (data.pages, data.file_count, data.bytes):
        raise AppError(
            422,
            "manifest_incomplete",
            "The manifest received doesn't match what was announced.",
            {"received": {"pages": pages, "file_count": files, "bytes": size}},
        )
