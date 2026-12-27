"""Serving a copy job's plan, for the launcher to hand to wah-copyd (dev-docs/03 §3)."""

import math
from collections import defaultdict
from itertools import batched

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import AssetFile, CopyJob, Offload, PlanAction
from wah_server.schemas.offloads import PAGE_LINES, PlanLine, PlanPage
from wah_server.services.common import get_by_uuid
from wah_server.services.copy_destinations import newest_tries

CHUNK = 500  # SQLite caps the number of bound parameters


def plan_page(db: Session, uuid: str, page: int) -> PlanPage:
    """One page of a committed job's plan. It lists every file of the source; what isn't this
    job's says skip."""
    job = get_by_uuid(db, CopyJob, uuid)
    if job.committed_at is None:
        raise AppError(409, "offload_not_committed", "Commit the manifest first.")
    rows = db.scalars(
        select(AssetFile)
        .where(_listed(job.offload))
        .order_by(AssetFile.card_relative_path)
        .offset((page - 1) * PAGE_LINES)
        .limit(PAGE_LINES)
    )
    files = list(rows)
    targets = _targets(db, job, [media.id for media in files])
    lines = [_plan_line(job, media, targets.get(media.id, {})) for media in files]
    return PlanPage(page=page, pages=page_count(db, job.offload), lines=lines)


def page_count(db: Session, offload: Offload) -> int:
    """How many pages each of the offload's plans has."""
    total = db.scalar(select(func.count()).where(_listed(offload))) or 0
    return max(1, math.ceil(total / PAGE_LINES))


def _listed(offload: Offload) -> ColumnElement[bool]:
    return (AssetFile.offload_id == offload.id) & (AssetFile.attempt == offload.attempt)


def _targets(db: Session, job: CopyJob, file_ids: list[int]) -> dict[int, dict[str, str]]:
    """Where each card file goes: its path under each destination root."""
    targets: dict[int, dict[str, str]] = defaultdict(dict)
    for destination in newest_tries(job):
        root = destination.absolute_destination_path
        for chunk in batched(file_ids, CHUNK, strict=False):
            rows = db.execute(
                select(AssetFile.source_file_id, AssetFile.path).where(
                    AssetFile.offload_destination_id == destination.id,
                    AssetFile.source_file_id.in_(chunk),
                )
            )
            for file_id, path in rows:
                targets[file_id or 0][root] = destination.target_of(path or "")
    return targets


def _plan_line(job: CopyJob, media: AssetFile, targets: dict[str, str]) -> PlanLine:
    action = PlanAction.COPY if targets else PlanAction.SKIP
    if media.copy_job_id == job.id:
        action = PlanAction.IN_PLACE
    return PlanLine(
        path=media.card_relative_path or "",
        clip=None,
        action=action,
        asset_type=media.asset_type_key,
        targets=targets,
    )
