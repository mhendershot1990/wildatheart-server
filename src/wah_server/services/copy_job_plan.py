"""Serving a copy job's plan, for the launcher to hand to wah-copyd (dev-docs/03 §3)."""

import math

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import AssetFile, CopyJob, Offload, PlanAction, PlanState
from wah_server.schemas.offloads import PAGE_LINES, PlanLine, PlanPage
from wah_server.services.common import get_by_uuid
from wah_server.services.plan_summary import ACTIONS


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
    lines = [_plan_line(job, media) for media in rows]
    return PlanPage(page=page, pages=page_count(db, job.offload), lines=lines)


def page_count(db: Session, offload: Offload) -> int:
    """How many pages each of the offload's plans has."""
    total = db.scalar(select(func.count()).where(_listed(offload))) or 0
    return max(1, math.ceil(total / PAGE_LINES))


def _listed(offload: Offload) -> ColumnElement[bool]:
    return (AssetFile.offload_id == offload.id) & (AssetFile.attempt == offload.attempt)


def _plan_line(job: CopyJob, media: AssetFile) -> PlanLine:
    path = media.card_relative_path or ""
    if media.copy_job_id != job.id:
        return PlanLine(
            path=path,
            clip=None,
            action=PlanAction.SKIP,
            asset_type=media.asset_type_key,
            target_folder=None,
            target=None,
        )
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
