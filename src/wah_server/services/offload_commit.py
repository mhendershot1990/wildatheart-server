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
    AssetFile,
    CardFormat,
    CardStatus,
    ManifestLine,
    Offload,
    OffloadStatus,
    PlanState,
    UploadPage,
)
from wah_server.schemas.offloads import PAGE_LINES, ManifestCommit, PlanLine, PlanPage
from wah_server.services import audit
from wah_server.services.clip_grouping import group_files
from wah_server.services.common import get_by_uuid
from wah_server.services.copy_plan import PlanInputs, build_plan
from wah_server.services.file_types import load_file_types
from wah_server.services.media_writer import write_plan
from wah_server.services.offload_register import get_registering
from wah_server.services.offload_reopen import MANIFEST
from wah_server.services.plan_exclusions import ensure_known
from wah_server.services.plan_overrides import ensure_known_paths, ensure_usable
from wah_server.services.plan_requirements import refuse_missing
from wah_server.services.plan_summary import ACTIONS, refuse_conflicts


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
    ensure_known(offload.excluded_paths, manifest)
    ensure_known_paths(offload.profile_overrides, manifest)
    ensure_usable(db, offload.project, offload.layout, offload.profile_overrides)
    grouping = group_files(sorted(manifest), load_file_types(db))
    offload.card_format = CardFormat(grouping.card_format)
    plan = build_plan(db, offload.project, offload_inputs(offload), grouping)
    refuse_missing(db, offload.project, plan.missing)
    refuse_conflicts(db, offload.project_id, offload.id, plan)
    written = write_plan(db, offload, plan, manifest, grouping.loose)
    db.execute(delete(ManifestLine).where(ManifestLine.offload_id == offload.id))
    offload.planned_file_count = written.planned_files
    offload.planned_bytes = written.planned_bytes
    offload.status = OffloadStatus.PENDING
    offload.committed_at = utcnow()
    offload.card_status = CardStatus.OFFLOADING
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


def offload_inputs(offload: Offload) -> PlanInputs:
    """What the offload says about the plan."""
    return PlanInputs(
        roll_name=offload.name,
        camera=offload.camera,
        day=offload.day,
        layout=offload.layout,
        as_is_folder=offload.as_is_folder,
        excluded=frozenset(offload.excluded_paths),
        overrides=offload.profile_overrides,
    )


def plan_page(db: Session, uuid: str, page: int) -> PlanPage:
    """One page of the committed plan, for the launcher to hand to wah-copyd."""
    offload = get_by_uuid(db, Offload, uuid)
    if offload.committed_at is None:
        raise AppError(409, "offload_not_committed", "Commit the manifest first.")
    files = (AssetFile.offload_id == offload.id) & (AssetFile.attempt == offload.attempt)
    total = db.scalar(select(func.count()).where(files)) or 0
    rows = db.scalars(
        select(AssetFile)
        .where(files)
        .order_by(AssetFile.card_relative_path)
        .offset((page - 1) * PAGE_LINES)
        .limit(PAGE_LINES)
    )
    lines = [_plan_line(f) for f in rows]
    return PlanPage(page=page, pages=max(1, math.ceil(total / PAGE_LINES)), lines=lines)


def _plan_line(media: AssetFile) -> PlanLine:
    path = media.card_relative_path or ""
    folder = None
    if media.relative_path is not None:
        folder = media.relative_path[: -len(path) - 1]
    return PlanLine(
        path=path,
        clip=None,
        action=ACTIONS[media.plan_state or PlanState.NOT_PLANNED],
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
