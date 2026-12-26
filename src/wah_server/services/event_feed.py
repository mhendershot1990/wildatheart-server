"""Which state changes become live events, and their small summaries (dev-docs/04 Live events).

Changes that write an audit row (projects, clip edits, assets, Resolve jobs, software,
backups, registering an offload, accepting/ignoring an issue) are turned into events here,
from `audit.record`. Changes the pipeline makes on its own without an audit row (offload
status, roll secured, issues raised or cleared) call the `*_changed` helpers directly.
"""

from typing import Any

from sqlalchemy.orm import Session, object_session

from wah_server.models import (
    Asset,
    CardStatus,
    CopyJob,
    Issue,
    Offload,
    Project,
    ResolveJob,
    ResolveJobStatus,
    SoftwareRelease,
)
from wah_server.services import events

JOB_DONE = {
    ResolveJobStatus.COMPLETED,
    ResolveJobStatus.COMPLETED_WITH_ERRORS,
    ResolveJobStatus.FAILED,
    ResolveJobStatus.CANCELED,
}
ISSUE_RESOLVED_ACTIONS = {"offload.issue.accepted", "offload.issue.ignored"}


def from_audit(db: Session, action: str, entity: object) -> None:
    """Stage the live event an audited change implies, if any."""
    staged = _audited_event(db, action, entity)
    if staged is not None:
        events.stage(db, *staged)


def offload_changed(offload: Offload) -> None:
    """offload.updated, on the session the offload belongs to."""
    events.stage(object_session(offload), "offload.updated", _offload(offload))


def card_changed(db: Session, offload: Offload, was_secured: bool) -> None:
    """roll.secured / roll.unsecured when a recompute moves it into or out of `secured`."""
    is_secured = offload.card_status is CardStatus.SECURED
    if is_secured == was_secured:
        return
    data = {"uuid": offload.uuid, "project": offload.project_uuid, "name": offload.name}
    events.stage(db, "roll.secured" if is_secured else "roll.unsecured", data)


def issue_changed(db: Session, issue: Issue) -> None:
    """issue.created for an open issue, issue.resolved once it has a resolution."""
    offload = db.get_one(Offload, issue.offload_id)
    job = db.get_one(CopyJob, issue.copy_job_id)
    data: dict[str, Any] = {
        "uuid": issue.uuid,
        "project": offload.project_uuid,
        "offload": offload.uuid,
        "copy_job": job.uuid,
        "kind": issue.kind.value,
        "severity": issue.severity.value,
    }
    if issue.resolution is None:
        events.stage(db, "issue.created", data)
        return
    events.stage(db, "issue.resolved", data | {"resolution": issue.resolution.value})


def metadata_filled(db: Session, offload: Offload, clips: int) -> None:
    """clip.updated for a page of probe results: one summary, not one event per clip."""
    data = {"project": offload.project_uuid, "offload": offload.uuid, "clips": clips}
    events.stage(db, "clip.updated", data)


def _audited_event(db: Session, action: str, entity: object) -> tuple[str, dict[str, Any]] | None:
    if isinstance(entity, Project):
        return "project.updated", {"uuid": entity.uuid, "project": entity.uuid}
    if isinstance(entity, Asset) and action == "clip.update":
        return "clip.updated", {"uuid": entity.uuid, "project": entity.project_uuid}
    if isinstance(entity, Asset):
        return "asset.updated", _asset(entity)
    if isinstance(entity, ResolveJob):
        return _job_event(action, entity), _job(entity)
    return _other_event(db, action, entity)


def _other_event(db: Session, action: str, entity: object) -> tuple[str, dict[str, Any]] | None:
    if isinstance(entity, Offload) and action == "offload.register":
        return "offload.updated", _offload(entity)
    if isinstance(entity, SoftwareRelease) and action == "software.promoted":
        return "software.promoted", _release(entity)
    if action in {"backup.completed", "backup.failed"}:
        return "system.backup", {"status": "ok" if action == "backup.completed" else "failed"}
    if isinstance(entity, Issue) and action in ISSUE_RESOLVED_ACTIONS:
        issue_changed(db, entity)
    return None


def _job_event(action: str, job: ResolveJob) -> str:
    if job.status in JOB_DONE:
        return "resolve_job.completed"
    if action == "resolve_job.create":
        return "resolve_job.queued"
    return "resolve_job.progress"


def _offload(offload: Offload) -> dict[str, Any]:
    return {
        "uuid": offload.uuid,
        "project": offload.project_uuid,
        "roll": offload.name,
        "roll_uuid": offload.uuid,
        "status": offload.status.value,
        "copy_jobs": {job.uuid: job.status.value for job in offload.jobs},
    }


def _asset(asset: Asset) -> dict[str, Any]:
    return {
        "uuid": asset.uuid,
        "project": asset.project_uuid,
        "asset_type": asset.asset_type_key,
        "status": asset.status.value,
    }


def _job(job: ResolveJob) -> dict[str, Any]:
    return {"uuid": job.uuid, "project": job.project.uuid, "status": job.status.value}


def _release(release: SoftwareRelease) -> dict[str, Any]:
    return {"uuid": release.uuid, "package": release.package.value, "version": release.version}
