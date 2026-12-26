"""Recomputing card file and clip statuses from verified copies (dev-docs/02 lifecycles)."""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import (
    Asset,
    AssetFile,
    AssetStatus,
    CopyStatus,
    FileRole,
    Offload,
    PlanState,
)
from wah_server.services.verified_copies import copy_counts

type FileState = tuple[FileRole, PlanState, CopyStatus]

ESSENCE_ROLES = {FileRole.ESSENCE, FileRole.AUDIO, FileRole.STILL}


def recompute_files(db: Session, files: list[AssetFile], required_copies: int) -> None:
    """copied / secured from distinct verified destinations whose checksum matches the source."""
    db.flush()
    copies = copy_counts(db, [media.id for media in files])
    for media in files:
        # A file that just failed has an open issue; earlier copies don't undo that.
        if media.plan_state is not PlanState.PLANNED or media.copy_status is CopyStatus.FAILED:
            continue
        count = copies.get(media.id, 0)
        if count >= required_copies:
            media.copy_status = CopyStatus.SECURED
        elif count:
            media.copy_status = CopyStatus.COPIED


def recompute_assets(db: Session, offload: Offload) -> None:
    """Every asset of the card, from its files' plan states and copy statuses."""
    db.flush()
    rows = db.execute(
        select(
            AssetFile.asset_id, AssetFile.role, AssetFile.plan_state, AssetFile.copy_status
        ).where(AssetFile.offload_id == offload.id, AssetFile.source_file_id.is_(None))
    ).all()
    by_asset: dict[int, list[FileState]] = defaultdict(list)
    for asset_id, role, plan_state, copy_status in rows:
        if plan_state is not None and copy_status is not None:
            by_asset[asset_id].append((role, plan_state, copy_status))
    for asset in db.scalars(select(Asset).where(Asset.offload_id == offload.id)):
        asset.status = asset_status(by_asset.get(asset.id, []))


def asset_status(files: list[FileState]) -> AssetStatus:
    """dev-docs/02 Asset: deliberately not planned, then problems, then copy progress."""
    if {plan for _, plan, _ in files} == {PlanState.NOT_PLANNED}:
        return AssetStatus.NOT_PLANNED
    essence = {status for role, _, status in files if role in ESSENCE_ROLES}
    if not {role for role, _, _ in files} & ESSENCE_ROLES:  # a document or Mac package
        essence = {status for role, _, status in files if role is not FileRole.SYSTEM}
    statuses = [status for _, plan, status in files if plan is not PlanState.NOT_PLANNED]
    return _problem(essence) or _progress(statuses)


def _problem(essence: set[CopyStatus]) -> AssetStatus | None:
    if CopyStatus.FAILED in essence:
        return AssetStatus.FAILED
    if CopyStatus.MISSING in essence:
        return AssetStatus.MISSING
    return None


def _progress(statuses: list[CopyStatus]) -> AssetStatus:
    done = {CopyStatus.SECURED, CopyStatus.INDEXED}
    if statuses and all(s is CopyStatus.INDEXED for s in statuses):
        return AssetStatus.INDEXED
    if statuses and all(s in done for s in statuses):
        return AssetStatus.SECURED
    if any(s in {CopyStatus.COPIED, CopyStatus.SECURED} for s in statuses):
        return AssetStatus.PARTIAL
    return AssetStatus.REGISTERED
