"""Resolve jobs as API responses; paths are given for the calling workstation (dev-docs/10)."""

from collections import Counter

from sqlalchemy.orm import Session

from wah_server.models import (
    Project,
    ResolveJob,
    ResolveJobItem,
    ResolveProject,
    ResolveProjectKind,
    User,
    Workstation,
)
from wah_server.schemas.resolve_jobs import JobDetail, JobItemOut, JobOut, ResolveProjectRef
from wah_server.services.cloud_loads import first_load
from wah_server.services.path_templates import effective_path_template
from wah_server.services.project_variables import project_values
from wah_server.services.resolve_clips import ClipInfo, describe
from wah_server.services.resolve_projects import resolve_project_name
from wah_server.services.skeleton import fixed_part
from wah_server.services.workstation_mounts import absolute_path, mount_path


def job_out(db: Session, job: ResolveJob) -> JobOut:
    """A job without its items (lists, send results)."""
    day = job.day
    return JobOut(
        uuid=job.uuid,
        project_uuid=job.project.uuid,
        project_code=job.project.code,
        shoot_day_uuid=day.uuid,
        day_number=day.day_number,
        session=day.session,
        day_date=day.date,
        workflow_uuid=job.workflow.uuid if job.workflow else None,
        workflow_label=job.workflow.label if job.workflow else None,
        resolve_project_key=job.resolve_project.key,
        target=job.target,
        target_workstation_uuid=_uuid(db, Workstation, job.target_workstation_id),
        target_user_uuid=_uuid(db, User, job.target_user_id),
        status=job.status,
        current_step=job.current_step,
        steps=job.steps,
        audio_sources=job.audio_sources,
        primary_recorder=job.primary_recorder,
        queue_position=job.queue_position,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        lease_expires_at=job.lease_expires_at,
        claimed_by_workstation_uuid=_uuid(db, Workstation, job.claimed_by_workstation_id),
        worker_kind=job.worker_kind,
        resolve_version=job.resolve_version,
        started_at=job.started_at,
        completed_at=job.completed_at,
        error=job.error,
        created_at=job.created_at,
        item_counts=dict(Counter(item.status.value for item in job.items)),
    )


def job_detail(db: Session, job: ResolveJob, workstation_id: int | None) -> JobDetail:
    """A job with its items, its Resolve project and paths on `workstation_id`."""
    infos = {info.clip.id: info for info in describe(db, [item.asset for item in job.items])}
    return JobDetail(
        **job_out(db, job).model_dump(),
        resolve_project=project_ref(db, job.resolve_project, workstation_id),
        project_folder=project_folder(db, job.project, workstation_id),
        items=[_item_out(db, item, infos[item.asset_id], workstation_id) for item in job.items],
    )


def item_out(db: Session, item: ResolveJobItem, workstation_id: int | None) -> JobItemOut:
    """One job item with its clip's bin and essence files."""
    return _item_out(db, item, describe(db, [item.asset])[0], workstation_id)


def _item_out(
    db: Session, item: ResolveJobItem, info: ClipInfo, workstation_id: int | None
) -> JobItemOut:
    clip = item.asset
    return JobItemOut(
        uuid=item.uuid,
        clip_uuid=clip.uuid,
        clip_name=clip.name,
        role=item.role,
        roll=clip.roll_name,
        camera=clip.camera_label,
        recorder=item.recorder,
        start_tc=clip.start_tc,
        fps=clip.fps,
        duration_frames=clip.duration_frames,
        bin=info.bin,
        steps=item.steps,
        files=[absolute_path(db, workstation_id, c.storage_root, c.path) for c in info.copies],
        status=item.status,
        progress=item.progress,
        flags=list(item.flags),
        error=item.error,
    )


def project_ref(
    db: Session, reference: ResolveProject, workstation_id: int | None
) -> ResolveProjectRef:
    """How to open a Resolve project; a cloud project's media path on this workstation."""
    cloud = reference.kind is ResolveProjectKind.CLOUD
    return ResolveProjectRef(
        key=reference.key,
        kind=reference.kind,
        project_name=resolve_project_name(db, reference),
        create_if_missing=reference.create_if_missing,
        db_type=reference.db_type,
        db_name=reference.db_name,
        db_ip=reference.db_ip,
        folder_path=reference.folder_path,
        cloud_media_path=cloud_media_path(db, reference, workstation_id) if cloud else None,
        cloud_sync_mode=reference.cloud_sync_mode.value if cloud else None,
        cloud_is_collab=reference.cloud_is_collab if cloud else None,
        cloud_first_load_media_path=first_load(db, reference, workstation_id),
    )


def cloud_media_path(
    db: Session, reference: ResolveProject, workstation_id: int | None
) -> str | None:
    """The cloud media path template's fixed folder (the part every day and roll share), on the
    workstation's own mount of its root."""
    if workstation_id is None or reference.cloud_media_template is None:
        return None
    path_template = effective_path_template(db, reference.project, reference.cloud_media_template)
    mount = mount_path(db, workstation_id, path_template.storage_root)
    if mount is None:
        return None
    folder = fixed_part(path_template.folder, project_values(db, reference.project))
    return f"{mount.rstrip('/')}/{folder}"


def project_folder(db: Session, project: Project, workstation_id: int | None) -> str | None:
    """The project folder on a workstation, or None when it doesn't mount the root."""
    return absolute_path(db, workstation_id, project.storage_root, project.root_path)


def _uuid(db: Session, model: type[Workstation] | type[User], row_id: int | None) -> str | None:
    return None if row_id is None else db.get_one(model, row_id).uuid
