"""Committing a manifest: group, plan, write clips and files; then serving the plan."""

import math
from collections import Counter
from dataclasses import dataclass
from typing import cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    AssetFile,
    CardFormat,
    CardStatus,
    Offload,
    OffloadStatus,
    PlanState,
)
from wah_server.models.config_bodies import WorkflowBody
from wah_server.models.config_bodies.workflows import CopyRow
from wah_server.schemas.offloads import PAGE_LINES, ManifestCommit, PlanLine, PlanPage
from wah_server.schemas.tags import FileTag
from wah_server.services import audit
from wah_server.services.clip_grouping import group_files
from wah_server.services.common import get_by_uuid
from wah_server.services.copy_plan import build_plan
from wah_server.services.file_types import load_file_types
from wah_server.services.media_writer import write_plan
from wah_server.services.plan_exclusions import ensure_known
from wah_server.services.plan_model import PlanInputs
from wah_server.services.plan_requirements import refuse_incomplete
from wah_server.services.plan_summary import ACTIONS, refuse_conflicts
from wah_server.services.plan_tags import ensure_known_paths, ensure_usable
from wah_server.services.project_variables import username
from wah_server.services.staged_manifest import (
    ManifestLine,
    count_pages,
    discard_manifest,
    get_registering,
    read_manifest,
)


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
    ensure_known(offload.excluded_paths, manifest)
    inputs = offload_inputs(offload, username(db, principal))
    ensure_known_paths(inputs.tags, manifest)
    ensure_usable(db, offload.project, inputs.tags, inputs.copy_rows)
    grouping = group_files(manifest, load_file_types(db))
    offload.card_format = CardFormat(grouping.card_format)
    plan = build_plan(db, offload.project, inputs, grouping)
    refuse_incomplete(db, offload.project, plan)
    refuse_conflicts(db, offload.project_id, offload.id, plan)
    written = write_plan(db, offload, plan, manifest)
    discard_manifest(db, offload)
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


def offload_inputs(offload: Offload, user: str) -> PlanInputs:
    """What the offload says about the plan."""
    return PlanInputs(
        roll_name=offload.name,
        camera=offload.camera,
        day=offload.day,
        user=user,
        workflow=cast(WorkflowBody, offload.workflow.data) if offload.workflow else None,
        copy_rows=read_copy_rows(offload),
        excluded=frozenset(offload.excluded_paths),
        tags=read_tags(offload),
    )


def read_tags(offload: Offload) -> dict[str, FileTag]:
    """The user's tags saved with the offload."""
    return {path: FileTag.model_validate(tag) for path, tag in offload.tags.items()}


def read_copy_rows(offload: Offload) -> tuple[CopyRow, ...]:
    """The user's own copy rows saved with the offload."""
    return tuple(CopyRow.model_validate(row) for row in offload.copy_rows)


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
    target = media.relative_path
    keeps_path = target is not None and f"/{target}".endswith(f"/{path}")
    return PlanLine(
        path=path,
        clip=None,
        action=ACTIONS[media.plan_state or PlanState.NOT_PLANNED],
        asset_type=media.asset_type_key,
        target_folder=target[: -len(path) - 1] if target is not None and keeps_path else None,
        target=target,
    )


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
