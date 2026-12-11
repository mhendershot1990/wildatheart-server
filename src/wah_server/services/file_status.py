"""Recomputing media file and clip statuses from verified copies (dev-docs/02 lifecycles)."""

from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.models import (
    Clip,
    ClipStatus,
    CopyStatus,
    FileCopy,
    FileRole,
    MediaFile,
    OffloadDestination,
    PlanState,
    Roll,
)

ESSENCE_ROLES = {FileRole.ESSENCE, FileRole.AUDIO, FileRole.STILL}


def recompute_files(db: Session, files: list[MediaFile], required_copies: int) -> None:
    """copied / secured from distinct verified destinations whose checksum matches the source."""
    for media in files:
        if media.plan_state is not PlanState.PLANNED or media.checksum is None:
            continue
        labels = db.scalar(
            select(func.count(func.distinct(OffloadDestination.label)))
            .join(FileCopy, FileCopy.offload_destination_id == OffloadDestination.id)
            .where(FileCopy.media_file_id == media.id, FileCopy.checksum == media.checksum)
        )
        if labels and labels >= required_copies:
            media.copy_status = CopyStatus.SECURED
        elif labels:
            media.copy_status = CopyStatus.COPIED


def recompute_clips(db: Session, roll: Roll) -> None:
    """Every clip of the roll, from its files' plan states and copy statuses."""
    rows = db.execute(
        select(
            MediaFile.clip_id, MediaFile.role, MediaFile.plan_state, MediaFile.copy_status
        ).where(MediaFile.roll_id == roll.id, MediaFile.clip_id.is_not(None))
    ).all()
    by_clip: dict[int, list[tuple[FileRole, PlanState, CopyStatus]]] = defaultdict(list)
    for clip_id, role, plan_state, copy_status in rows:
        if clip_id is not None:
            by_clip[clip_id].append((role, plan_state, copy_status))
    for clip in db.scalars(select(Clip).where(Clip.roll_id == roll.id)):
        clip.status = clip_status(by_clip.get(clip.id, []))


def clip_status(files: list[tuple[FileRole, PlanState, CopyStatus]]) -> ClipStatus:
    """dev-docs/02 Clip: deliberately not planned, then problems, then copy progress."""
    if {plan for _, plan, _ in files} == {PlanState.NOT_PLANNED}:
        return ClipStatus.NOT_PLANNED
    essence = {status for role, _, status in files if role in ESSENCE_ROLES}
    statuses = [status for _, plan, status in files if plan is not PlanState.NOT_PLANNED]
    return _problem(essence) or _progress(statuses)


def _problem(essence: set[CopyStatus]) -> ClipStatus | None:
    if CopyStatus.FAILED in essence:
        return ClipStatus.FAILED
    if CopyStatus.MISSING in essence:
        return ClipStatus.MISSING
    return None


def _progress(statuses: list[CopyStatus]) -> ClipStatus:
    done = {CopyStatus.SECURED, CopyStatus.INDEXED}
    if statuses and all(s is CopyStatus.INDEXED for s in statuses):
        return ClipStatus.INDEXED
    if statuses and all(s in done for s in statuses):
        return ClipStatus.SECURED
    if any(s in {CopyStatus.COPIED, CopyStatus.SECURED} for s in statuses):
        return ClipStatus.PARTIAL
    return ClipStatus.REGISTERED
