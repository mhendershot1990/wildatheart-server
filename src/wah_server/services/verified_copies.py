"""The verified copies of a card's files, across every attempt at offloading it.

A copy is a row of its own in asset_files that points at its card file. A new attempt never
makes one look lost: a file it didn't get to is as safe as its earlier copies made it.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import ColumnElement, bindparam, delete, func, select, update
from sqlalchemy.orm import Session, aliased

from wah_server.models import AssetFile, CopyStatus, Offload, OffloadDestination, PlanState

CHUNK = 500  # SQLite caps the number of bound parameters
BATCH = 1000


@dataclass
class _Safe:
    places: set[str] = field(default_factory=set)
    target: str = ""


def copy_counts(db: Session, file_ids: list[int]) -> dict[int, int]:
    """Distinct places holding a copy that matches the source, per card file. The same folder
    under two labels is one place."""
    source = aliased(AssetFile)
    stmt = (
        select(
            AssetFile.source_file_id, func.count(func.distinct(OffloadDestination.destination_path))
        )
        .join(OffloadDestination, AssetFile.offload_destination_id == OffloadDestination.id)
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
    """Give these card files back the verified copies (and place) they already had."""
    needed = offload.project.required_copies
    safe = _already_safe(db, offload, which)
    if secured_only:
        safe = {file_id: found for file_id, found in safe.items() if len(found.places) >= needed}
    if not safe:
        return
    places = free_places(db, offload.project_id, {i: found.target for i, found in safe.items()})
    rows = [
        {
            "_id": file_id,
            "relative_path": places.get(file_id),
            "plan_state": PlanState.PLANNED,
            "copy_status": CopyStatus.SECURED if len(found.places) >= needed else CopyStatus.COPIED,
        }
        for file_id, found in safe.items()
    ]
    # Clear the paths first: two files may be swapping places.
    update_files(db, [{"_id": row["_id"], "relative_path": None} for row in rows])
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


def _already_safe(db: Session, offload: Offload, which: ColumnElement[bool]) -> dict[int, _Safe]:
    copy = aliased(AssetFile)
    rows = db.execute(
        select(AssetFile.id, copy.path, OffloadDestination)
        .join(copy, copy.source_file_id == AssetFile.id)
        .join(OffloadDestination, copy.offload_destination_id == OffloadDestination.id)
        .where(
            AssetFile.offload_id == offload.id,
            which,
            copy.checksum == AssetFile.checksum,
        )
        .order_by(copy.id)
    )
    safe: dict[int, _Safe] = defaultdict(_Safe)
    for file_id, path, destination in rows:
        safe[file_id].places.add(destination.destination_path)
        safe[file_id].target = (path or "").removeprefix(f"{destination.destination_path}/")
    return safe


def free_places(db: Session, project_id: int, wanted: dict[int, str]) -> dict[int, str]:
    """Where each file goes back to, unless another file has been given its place since."""
    owner = {target: file_id for file_id, target in wanted.items()}
    targets = list(owner)
    for start in range(0, len(targets), CHUNK):
        rows = db.execute(
            select(AssetFile.id, AssetFile.relative_path).where(
                AssetFile.project_id == project_id,
                AssetFile.relative_path.in_(targets[start : start + CHUNK]),
            )
        )
        for file_id, path in rows:
            if path and file_id not in wanted:
                del owner[path]
    return {file_id: target for target, file_id in owner.items()}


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
