"""The verified copies of a card's files, across every attempt at offloading it.

A copy is a row of its own in asset_files that points at its card file. A new attempt never
makes one look lost: a file it didn't get to is as safe as its earlier copies made it.
"""

from typing import Any

from sqlalchemy import ColumnElement, String, bindparam, cast, delete, func, select, update
from sqlalchemy.orm import Session, aliased

from wah_server.models import AssetFile, CopyStatus, Offload, PlanState

CHUNK = 500  # SQLite caps the number of bound parameters
BATCH = 1000


def _drive_or_location(copy: type[AssetFile]) -> ColumnElement[str]:
    """What the copy is on. A shuttle drive is the first part of its path: `shuttle:<volume>`."""
    drive = func.substr(copy.path, 1, func.instr(copy.path + "/", "/") - 1)
    return func.coalesce(cast(copy.storage_root_id, String), drive)


def copy_counts(db: Session, file_ids: list[int]) -> dict[int, int]:
    """How many locations and drives hold a copy that matches the source, per card file. Two
    copies on the same one count once: they can be lost together."""
    source = aliased(AssetFile)
    stmt = (
        select(AssetFile.source_file_id, func.count(_drive_or_location(AssetFile).distinct()))
        .join(source, AssetFile.source_file_id == source.id)
        .where(AssetFile.checksum == source.checksum)
        .group_by(AssetFile.source_file_id)
    )
    counts: dict[int, int] = {}
    for start in range(0, len(file_ids), CHUNK):
        ids = file_ids[start : start + CHUNK]
        rows = db.execute(stmt.where(AssetFile.source_file_id.in_(ids)))
        counts |= {file_id: count for file_id, count in rows if file_id is not None}
    return counts


def restore_verified(
    db: Session, offload: Offload, which: ColumnElement[bool], *, secured_only: bool = False
) -> None:
    """Give these card files back the verified copies they already had."""
    needed = offload.project.required_copies
    safe = _already_safe(db, offload, which)
    rows = [
        {
            "_id": file_id,
            "plan_state": PlanState.PLANNED,
            "copy_status": CopyStatus.SECURED if count >= needed else CopyStatus.COPIED,
        }
        for file_id, count in safe.items()
        if count >= needed or not secured_only
    ]
    if rows:
        update_files(db, rows)
        db.expire_all()


def forget_copies(db: Session, file_ids: list[int]) -> None:
    """Drop the copies of files that changed on the card since."""
    for start in range(0, len(file_ids), CHUNK):
        ids = file_ids[start : start + CHUNK]
        db.execute(delete(AssetFile).where(AssetFile.source_file_id.in_(ids)))


def follow_sources(db: Session, offload: Offload) -> None:
    """After grouping, copies belong to the same asset as their card file."""
    source = aliased(AssetFile)
    owner = select(source.asset_id).where(source.id == AssetFile.source_file_id).scalar_subquery()
    db.execute(
        update(AssetFile)
        .where(AssetFile.offload_id == offload.id, AssetFile.source_file_id.is_not(None))
        .values(asset_id=owner)
        .execution_options(synchronize_session=False)
    )


def _already_safe(db: Session, offload: Offload, which: ColumnElement[bool]) -> dict[int, int]:
    """How many locations and drives hold a good copy, for those of these files that have one."""
    copy = aliased(AssetFile)
    rows = db.execute(
        select(AssetFile.id, func.count(_drive_or_location(copy).distinct()))
        .join(copy, copy.source_file_id == AssetFile.id)
        .where(AssetFile.offload_id == offload.id, which, copy.checksum == AssetFile.checksum)
        .group_by(AssetFile.id)
    )
    return {file_id: count for file_id, count in rows}


def update_files(db: Session, rows: list[dict[str, Any]]) -> None:
    """Change many files at once, each row naming its file as `_id` (all with the same keys)."""
    stmt = (
        update(AssetFile)
        .where(AssetFile.id == bindparam("_id"))
        .values({name: bindparam(name) for name in rows[0] if name != "_id"})
        .execution_options(synchronize_session=False)
    )
    db.flush()
    for start in range(0, len(rows), BATCH):
        db.connection().execute(stmt, rows[start : start + BATCH])
