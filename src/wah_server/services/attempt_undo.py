"""Putting a card's files back as the last finished attempt left them (dev-docs/03 §2)."""

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from wah_server.models import Asset, AssetFile, CopyStatus, FileRole, Offload, PlanState
from wah_server.services.verified_copies import free_places, update_files

# What a new attempt's plan overwrites; kept in asset_files.before_attempt.
REMEMBERED = (
    "attempt",
    "plan_state",
    "copy_status",
    "copy_job_id",
    "relative_path",
    "path_template_id",
    "asset_type_id",
)


def put_files_back(db: Session, offload: Offload, attempt: int) -> None:
    """Undo the current attempt's plan. A file that is new or changed since `attempt` waits
    for a copy job: nothing safe is known about it."""
    unknown: dict[str, Any] = {
        **dict.fromkeys(REMEMBERED),
        "attempt": attempt,
        "plan_state": PlanState.WAITING,
        "copy_status": CopyStatus.WAITING,
    }
    found = db.execute(
        select(AssetFile.id, AssetFile.before_attempt, AssetFile.asset_type_id).where(
            AssetFile.offload_id == offload.id,
            AssetFile.source_file_id.is_(None),
            AssetFile.attempt == offload.attempt,
        )
    ).all()
    rows = [
        {
            "_id": file_id,
            "before_attempt": None,
            **(before or {**unknown, "asset_type_id": asset_type_id}),
        }
        for file_id, before, asset_type_id in found
    ]
    if not rows:
        return
    # Clear the paths first: two files may be swapping places.
    update_files(db, [{"_id": row["_id"], "relative_path": None} for row in rows])
    wanted = {row["_id"]: row["relative_path"] for row in rows if row["relative_path"]}
    places = free_places(db, offload.project_id, wanted)
    update_files(db, [{**row, "relative_path": places.get(row["_id"])} for row in rows])
    _retag_assets(db, offload)
    db.expire_all()


def _retag_assets(db: Session, offload: Offload) -> None:
    """An asset has the type of its files; its sidecars may have their own."""
    of_files = (
        select(AssetFile.asset_type_id)
        .where(
            AssetFile.asset_id == Asset.id,
            AssetFile.source_file_id.is_(None),
            AssetFile.role != FileRole.SIDECAR,
        )
        .order_by(AssetFile.id)
        .limit(1)
        .scalar_subquery()
    )
    db.execute(
        update(Asset)
        .where(Asset.offload_id == offload.id)
        .values(asset_type_id=of_files)
        .execution_options(synchronize_session=False)
    )
