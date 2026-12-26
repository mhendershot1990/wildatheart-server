"""Setting up an offload's copy jobs and their destinations (dev-docs/03 §2)."""

from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import (
    CopyJob,
    Offload,
    OffloadDestination,
    PlanState,
    VerifyMode,
    Workflow,
    Workstation,
)
from wah_server.models.enums import ExtraChecksum
from wah_server.schemas.offloads import CopyJobRequest, DestinationRequest
from wah_server.services.plan_model import TAKEN, Plan, PlannedFile
from wah_server.services.workflows import offload_workflow
from wah_server.services.workstation_mounts import require_mount


def add_requested(db: Session, offload: Offload, requests: list[CopyJobRequest]) -> list[CopyJob]:
    """One new copy job per request, in the current attempt."""
    jobs: list[CopyJob] = []
    for request in requests:
        jobs.append(_job(db, offload, request))
        db.add(jobs[-1])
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
        if file.decision.state in TAKEN:
            taken.setdefault(file.decision.workflow, []).append(file)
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
        destinations=_destinations(db, offload, request.destinations),
    )


def _checksums(workflow: Workflow | None, request: CopyJobRequest) -> list[ExtraChecksum]:
    if request.extra_checksums is not None:
        return request.extra_checksums
    return list(workflow.extra_checksums) if workflow else []


def _destinations(
    db: Session, offload: Offload, requests: list[DestinationRequest]
) -> list[OffloadDestination]:
    nas_mount = ""
    if any(r.kind == "nas" for r in requests):
        station = db.get_one(Workstation, offload.workstation_id)
        nas_mount = require_mount(db, station.id, offload.project.storage_root)
    return [_destination(offload, nas_mount, request) for request in requests]


def _destination(
    offload: Offload, nas_mount: str, request: DestinationRequest
) -> OffloadDestination:
    """NAS: the project folder on its storage root. Shuttle: `<volume>/<project code>`."""
    project = offload.project
    storage_root_id = None
    if request.kind == "nas":
        storage_root_id = project.storage_root_id
        relative = project.root_path
        absolute = f"{nas_mount.rstrip('/')}/{project.root_path}"
    else:
        volume = (request.volume_path or "").rstrip("/")
        relative = f"shuttle:{volume.rsplit('/', 1)[-1]}/{project.code}"
        absolute = f"{volume}/{project.code}"
    return OffloadDestination(
        storage_root_id=storage_root_id,
        label=request.label,
        destination_path=relative,
        absolute_destination_path=absolute,
    )
