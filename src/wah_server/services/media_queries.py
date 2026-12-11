"""Reading offloads, clips and media files (dev-docs/04 Offloads, Clips)."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import (
    Clip,
    ClipStatus,
    CopyStatus,
    MediaFile,
    MetadataStatus,
    Offload,
    OffloadStatus,
    PlanState,
    Project,
    Roll,
)
from wah_server.services.common import PageRequest, get_by_uuid, paginate


@dataclass(frozen=True)
class ClipFilters:
    roll_uuid: str | None = None
    status: ClipStatus | None = None
    metadata_status: MetadataStatus | None = None


def list_offloads(
    db: Session, project_uuid: str | None, status: OffloadStatus | None, page: PageRequest
) -> tuple[list[Offload], str | None]:
    """Offloads newest first, by project and/or status."""
    stmt = select(Offload)
    if project_uuid is not None:
        stmt = stmt.where(Offload.project_id == get_by_uuid(db, Project, project_uuid).id)
    if status is not None:
        stmt = stmt.where(Offload.status == status)
    return paginate(db, stmt, Offload, page)


def list_clips(
    db: Session, project_uuid: str, filters: ClipFilters, page: PageRequest
) -> tuple[list[Clip], str | None]:
    """A project's clips newest first, by roll, status and/or metadata status."""
    stmt = select(Clip).where(Clip.project_id == get_by_uuid(db, Project, project_uuid).id)
    if filters.roll_uuid is not None:
        stmt = stmt.where(Clip.roll.has(Roll.uuid == filters.roll_uuid))
    if filters.status is not None:
        stmt = stmt.where(Clip.status == filters.status)
    if filters.metadata_status is not None:
        stmt = stmt.where(Clip.metadata_status == filters.metadata_status)
    return paginate(db, stmt, Clip, page)


def list_files(
    db: Session,
    offload_uuid: str,
    status: tuple[CopyStatus | None, PlanState | None],
    after_id: int | None,
    limit: int,
) -> tuple[list[MediaFile], int | None]:
    """An offload's files by id (media files have no public uuid; the cursor is the id)."""
    copy_status, plan_state = status
    offload = get_by_uuid(db, Offload, offload_uuid)
    stmt = select(MediaFile).where(MediaFile.offload_id == offload.id)
    if copy_status is not None:
        stmt = stmt.where(MediaFile.copy_status == copy_status)
    if plan_state is not None:
        stmt = stmt.where(MediaFile.plan_state == plan_state)
    if after_id is not None:
        stmt = stmt.where(MediaFile.id > after_id)
    rows = list(db.scalars(stmt.order_by(MediaFile.id).limit(limit + 1)))
    if len(rows) <= limit:
        return rows, None
    return rows[:limit], rows[limit - 1].id
