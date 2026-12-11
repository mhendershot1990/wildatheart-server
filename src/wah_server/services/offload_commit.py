"""Committing a manifest: group, plan, write clips and files; then serving the plan."""

import math
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    CardFormat,
    ManifestLine,
    MediaFile,
    Offload,
    OffloadStatus,
    PlanAction,
    PlanState,
    RollStatus,
    UploadPage,
)
from wah_server.schemas.offloads import PAGE_LINES, ManifestCommit, PlanLine, PlanPage
from wah_server.services import audit
from wah_server.services.clip_grouping import group_files
from wah_server.services.common import get_by_uuid
from wah_server.services.copy_plan import build_plan
from wah_server.services.media_writer import write_plan
from wah_server.services.offload_register import MANIFEST, get_registering

ACTIONS = {
    PlanState.PLANNED: PlanAction.COPY,
    PlanState.NOT_PLANNED: PlanAction.SKIP,
    PlanState.IN_PLACE: PlanAction.IN_PLACE,
}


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
    _check_totals(db, offload, data)
    manifest = {
        line.path: line
        for line in db.scalars(select(ManifestLine).where(ManifestLine.offload_id == offload.id))
    }
    grouping = group_files(sorted(manifest))
    roll = offload.roll
    roll.card_format = CardFormat(grouping.card_format)
    plan = build_plan(db, offload.project, roll, grouping)
    written = write_plan(db, offload, plan, manifest, grouping.loose)
    _ensure_targets_unique(db, offload)
    db.execute(delete(ManifestLine).where(ManifestLine.offload_id == offload.id))
    offload.planned_file_count = written.planned_files
    offload.planned_bytes = written.planned_bytes
    offload.status = OffloadStatus.PENDING
    offload.committed_at = utcnow()
    roll.status = RollStatus.OFFLOADING
    db.flush()
    counts = {state.value: n for state, n in written.by_state.items()}
    after = {"card_format": grouping.card_format, "clips": written.clips, "files": counts}
    audit.record(db, principal.actor, "offload.register", offload, audit.Change(after=after))
    return Committed(
        offload=offload,
        card_format=grouping.card_format,
        clip_count=written.clips,
        by_state=written.by_state,
        plan_pages=max(1, math.ceil(len(manifest) / PAGE_LINES)),
    )


def plan_page(db: Session, uuid: str, page: int) -> PlanPage:
    """One page of the committed plan, for the launcher to hand to wah-copyd."""
    offload = get_by_uuid(db, Offload, uuid)
    if offload.committed_at is None:
        raise AppError(409, "offload_not_committed", "Commit the manifest first.")
    files = MediaFile.offload_id == offload.id
    total = db.scalar(select(func.count()).where(files)) or 0
    rows = db.scalars(
        select(MediaFile)
        .where(files)
        .order_by(MediaFile.card_relative_path)
        .offset((page - 1) * PAGE_LINES)
        .limit(PAGE_LINES)
    )
    lines = [_plan_line(f) for f in rows]
    return PlanPage(page=page, pages=max(1, math.ceil(total / PAGE_LINES)), lines=lines)


def _plan_line(media: MediaFile) -> PlanLine:
    folder = None
    if media.relative_path is not None:
        folder = media.relative_path[: -len(media.card_relative_path) - 1]
    return PlanLine(
        path=media.card_relative_path,
        clip=None,
        action=ACTIONS[media.plan_state],
        asset_type=media.asset_type.key,
        target_folder=folder,
        target=media.relative_path,
    )


def _check_totals(db: Session, offload: Offload, data: ManifestCommit) -> None:
    """The staged manifest must be exactly what the launcher says it sent."""
    pages = db.scalar(
        select(func.count()).where(
            UploadPage.offload_id == offload.id, UploadPage.stream == MANIFEST
        )
    )
    files, size = db.execute(
        select(func.count(), func.coalesce(func.sum(ManifestLine.size_bytes), 0)).where(
            ManifestLine.offload_id == offload.id
        )
    ).one()
    if (pages, files, size) != (data.pages, data.file_count, data.bytes):
        raise AppError(
            422,
            "manifest_incomplete",
            "The manifest received doesn't match what was announced.",
            {"received": {"pages": pages, "file_count": files, "bytes": size}},
        )


def _ensure_targets_unique(db: Session, offload: Offload) -> None:
    """Two files (e.g. from two cards) may never be planned to the same path."""
    mine = select(MediaFile.relative_path).where(
        MediaFile.offload_id == offload.id, MediaFile.relative_path.is_not(None)
    )
    clash = db.scalars(
        select(MediaFile.relative_path)
        .where(
            MediaFile.project_id == offload.project_id,
            MediaFile.roll_id != offload.roll_id,
            MediaFile.relative_path.in_(mine),
        )
        .limit(20)
    ).all()
    if clash:
        raise AppError(
            409,
            "plan_target_conflict",
            "Some planned paths are already used by another roll's files.",
            {"paths": list(clash)},
        )
