"""Setting up an offload's copy jobs and their destinations (dev-docs/03 §2)."""

from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models import (
    CopyJob,
    Offload,
    OffloadDestination,
    PlanState,
    StorageRoot,
    VerifyMode,
    Workflow,
)
from wah_server.models.enums import ExtraChecksum
from wah_server.schemas.offloads import CopyJobRequest, DestinationRequest
from wah_server.services.copy_job_resolve import ask_resolve
from wah_server.services.path_templates import effective_path_template, ensure_offloadable
from wah_server.services.plan_model import Plan, PlannedFile
from wah_server.services.workflows import offload_workflow
from wah_server.services.workstation_mounts import require_mount


def add_requested(
    db: Session, principal: Principal, offload: Offload, requests: list[CopyJobRequest]
) -> list[CopyJob]:
    """One new copy job per request, in the current attempt."""
    jobs: list[CopyJob] = []
    for request in requests:
        jobs.append(_job(db, offload, request))
        db.add(jobs[-1])
        if request.resolve is not None:
            ask_resolve(db, principal, jobs[-1], request.resolve)
    db.flush()
    return jobs


def drop_jobs(db: Session, offload: Offload) -> None:
    """Remove the current attempt's jobs: nothing was registered for them yet."""
    for job in offload.jobs:
        offload.all_jobs.remove(job)
    db.flush()


def give_files(jobs: list[CopyJob], plan: Plan, sizes: dict[str, int]) -> dict[str | None, CopyJob]:
    """Match the plan's files to these jobs, by workflow. A job without files is refused, and
    so are files placed by hand without a job for them."""
    by_workflow = {job.workflow_uuid: job for job in jobs}
    taken: dict[str | None, list[PlannedFile]] = {}
    for file in plan.files():
        for take in file.decision.takes:
            taken.setdefault(take.workflow, []).append(file)
    empty = [job.label for uuid, job in by_workflow.items() if uuid not in taken]
    if empty:
        raise AppError(
            422,
            "empty_copy_job",
            f"Nothing to copy for: {', '.join(empty)}. Remove it, or change its rows.",
            {"copy_jobs": empty},
        )
    if not taken.keys() <= by_workflow.keys():
        raise AppError(
            422,
            "hand_job_needed",
            "Some files were placed by hand. Add a copy job without a workflow for them.",
            {"count": len(taken[None])},
        )
    for uuid, files in taken.items():
        planned = [f for f in files if f.decision.state is PlanState.PLANNED]
        by_workflow[uuid].planned_file_count = len(planned)
        by_workflow[uuid].planned_bytes = sum(sizes[f.path] for f in planned)
    return by_workflow


def _job(db: Session, offload: Offload, request: CopyJobRequest) -> CopyJob:
    picked = request.workflow
    workflow = offload_workflow(db, offload.project, picked) if picked else None
    mode = workflow.verify_mode if workflow else VerifyMode.VERIFIED_WITH_SOURCE
    return CopyJob(
        offload=offload,
        attempt=offload.attempt,
        workflow=workflow,
        verify_mode=request.verify_mode or mode,
        extra_checksums=_checksums(workflow, request),
        to_locations=any(d.kind == "locations" for d in request.destinations),
        destinations=[_drive(db, offload, d) for d in request.destinations if d.kind == "shuttle"],
    )


def _checksums(workflow: Workflow | None, request: CopyJobRequest) -> list[ExtraChecksum]:
    if request.extra_checksums is not None:
        return request.extra_checksums
    return list(workflow.extra_checksums) if workflow else []


def _drive(db: Session, offload: Offload, request: DestinationRequest) -> OffloadDestination:
    """A shuttle drive; everything on it starts at its top."""
    volume = (request.volume_path or "").rstrip("/")
    own = None
    if request.path_template is not None:
        own = effective_path_template(db, offload.project, request.path_template)
        ensure_offloadable(own)
    return OffloadDestination(
        label=request.label or "",
        destination_path=f"shuttle:{volume.rsplit('/', 1)[-1]}",
        absolute_destination_path=volume,
        path_template=own,
    )


def add_locations(db: Session, offload: Offload, jobs: list[CopyJob], plan: Plan) -> None:
    """Give each job that copies to locations a destination for every one its files go to."""
    used: dict[str | None, dict[int, StorageRoot]] = {}
    for take in (take for file in plan.files() for take in file.decision.takes):
        roots = [place.path_template.storage_root for place in take.places]
        used.setdefault(take.workflow, {}).update({root.id: root for root in roots})
    for job in (job for job in jobs if job.to_locations):
        for root in used.get(job.workflow_uuid, {}).values():
            job.destinations.append(_location(db, offload, job, root))
    db.flush()


def _location(db: Session, offload: Offload, job: CopyJob, root: StorageRoot) -> OffloadDestination:
    """The whole location, as the offload's workstation sees it."""
    if offload.workstation_id is None:
        raise AppError(422, "workstation_required", "Send X-WAH-Workstation with offloads.")
    taken = {destination.label for destination in job.destinations}
    return OffloadDestination(
        storage_root_id=root.id,
        label=f"{root.label} ({root.key})" if root.label in taken else root.label,
        destination_path="",
        absolute_destination_path=require_mount(db, offload.workstation_id, root).rstrip("/"),
    )
