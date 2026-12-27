"""Where a card's files are, or will be, on the locations (dev-docs/03 Copy plans)."""

from itertools import batched

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from wah_server.models import (
    AssetFile,
    CopyJob,
    CopyStatus,
    Offload,
    OffloadDestination,
    Project,
    StorageRoot,
)
from wah_server.services.roll_names import sanitize

CHUNK = 500  # SQLite caps the number of bound parameters


def holds_its_place() -> ColumnElement[bool]:
    """Files that are there, or that a copy job of an offload's current attempt will write."""
    current = (
        select(OffloadDestination.id)
        .join(CopyJob, OffloadDestination.copy_job_id == CopyJob.id)
        .join(Offload, CopyJob.offload_id == Offload.id)
        .where(CopyJob.attempt == Offload.attempt)
    )
    return (
        AssetFile.copy_status.is_(None)
        | (AssetFile.copy_status != CopyStatus.EXPECTED)
        | AssetFile.offload_destination_id.in_(current)
    )


def is_there(copy: AssetFile) -> bool:
    """The copy was made, not only planned."""
    return copy.copy_status is not CopyStatus.EXPECTED


def copies_to_use(db: Session, project: Project, file_ids: list[int]) -> dict[int, AssetFile]:
    """The copy of each card file that tools should use. It is on a location: a copy that is
    there before a planned one, in the project folder before elsewhere, the newest first."""

    def rank(copy: AssetFile) -> tuple[bool, bool, int]:
        path, root = copy.path or "", copy.storage_root_key or ""
        return is_there(copy), project.relative(root, path) != path, copy.id

    best: dict[int, AssetFile] = {}
    for chunk in batched(file_ids, CHUNK, strict=False):
        copies = db.scalars(
            select(AssetFile).where(
                AssetFile.source_file_id.in_(chunk),
                AssetFile.storage_root_id.is_not(None),
                holds_its_place(),
            )
        )
        for copy in copies:
            known = best.get(copy.source_file_id or 0)
            if known is None or rank(copy) > rank(known):
                best[copy.source_file_id or 0] = copy
    return best


def shown_path(project: Project, file: AssetFile) -> str:
    """Its path in the project folder; elsewhere `<location>/<path on it>`."""
    path = file.path or ""
    if file.storage_root is None:
        return path
    relative = project.relative(file.storage_root.key, path)
    return relative if relative != path else f"{location_folder(file.storage_root)}/{path}"


def location_folder(root: StorageRoot) -> str:
    """The folder that stands for a location on a shuttle drive and in Resolve's bins."""
    return sanitize(root.label)
