"""Adding copy jobs to a registered offload, for the files that still wait for one."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.errors import AppError
from wah_server.models import AssetFile, CopyStatus, Offload, OffloadStatus, PlanState
from wah_server.schemas.offloads import JobsAdded
from wah_server.services import audit
from wah_server.services.common import get_by_uuid
from wah_server.services.copy_job_setup import add_requested
from wah_server.services.offload_commit import Committed, apply_choices, register_plan
from wah_server.services.project_guard import ensure_active
from wah_server.services.staged_manifest import ManifestLine, SourceFiles


def add_jobs(db: Session, principal: Principal, uuid: str, data: JobsAdded) -> Committed:
    """Plan the waiting files with these jobs; the other files keep their plan."""
    offload = get_by_uuid(db, Offload, uuid)
    ensure_active(offload.project)
    source = waiting_files(db, offload)
    apply_choices(offload, data)
    jobs = add_requested(db, principal, offload, data.jobs)
    done = register_plan(db, principal, offload, jobs, source)
    after = {
        "copy_jobs": [job.label for job in jobs],
        "files": {state.value: n for state, n in done.by_state.items()},
    }
    audit.record(db, principal.actor, "offload.add_jobs", offload, audit.Change(after=after))
    return done


def waiting_files(db: Session, offload: Offload) -> SourceFiles:
    """The manifest as registered, and the paths in it that no copy job has taken."""
    if offload.committed_at is None or offload.status is OffloadStatus.REGISTERING:
        raise AppError(409, "offload_not_committed", "Commit the manifest first.")
    rows = db.execute(
        select(
            AssetFile.card_relative_path,
            AssetFile.size_bytes,
            AssetFile.source_mtime,
            AssetFile.plan_state,
        ).where(
            AssetFile.offload_id == offload.id,
            AssetFile.attempt == offload.attempt,
            AssetFile.copy_status != CopyStatus.UNEXPECTED,
        )
    ).all()
    waiting = {str(path) for path, *_, state in rows if state is PlanState.WAITING}
    if not waiting:
        raise AppError(409, "nothing_waiting", "Every file of this offload has its copy job.")
    manifest = {str(p): ManifestLine(str(p), size or 0, mtime) for p, size, mtime, _ in rows}
    return SourceFiles(manifest, waiting)
