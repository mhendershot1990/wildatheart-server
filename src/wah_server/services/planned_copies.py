"""One row per copy a plan makes: which destination it goes to, and its path there."""

from collections.abc import Iterator
from itertools import batched
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.models import AssetFile, CopyJob, CopyStatus, Offload, OffloadDestination
from wah_server.services.file_places import location_folder
from wah_server.services.plan_model import Place, Plan, Take

BATCH = 1000
LIKE_SOURCE = ("asset_id", "asset_type_id", "role", "filename", "extension", "size_bytes")


def add_planned_copies(
    db: Session, offload: Offload, plan: Plan, takes: dict[str | None, CopyJob]
) -> None:
    """Record every copy the jobs (`takes`, by workflow) will make of the plan's files."""
    sources = _sources(db, offload)
    now = utcnow()
    for batch in batched(_copies(plan, takes), BATCH, strict=False):
        rows = [
            {
                **sources[card_path],
                **copy,
                "project_id": offload.project_id,
                "offload_id": offload.id,
                "copy_status": CopyStatus.EXPECTED,
                "created_at": now,
                "updated_at": now,
            }
            for card_path, copy in batch
        ]
        db.execute(insert(AssetFile), rows)


def _sources(db: Session, offload: Offload) -> dict[str, dict[str, Any]]:
    """What a copy has from its card file, by path on the card."""
    columns = [getattr(AssetFile, name) for name in LIKE_SOURCE]
    rows = db.execute(
        select(AssetFile.card_relative_path, AssetFile.id, *columns).where(
            AssetFile.offload_id == offload.id, AssetFile.card_relative_path.is_not(None)
        )
    )
    names = ("source_file_id", *LIKE_SOURCE)
    return {str(path): dict(zip(names, values, strict=True)) for path, *values in rows}


def _copies(plan: Plan, takes: dict[str | None, CopyJob]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Each file's path on the card, with one of its copies."""
    for file, take in ((f, t) for f in plan.files() for t in f.decision.takes):
        for destination in takes[take.workflow].destinations:
            if place := _place(destination, take):
                yield file.path, _copy(destination, place, file.path)


def _copy(destination: OffloadDestination, place: Place, path: str) -> dict[str, Any]:
    return {
        "offload_destination_id": destination.id,
        "storage_root_id": destination.storage_root_id,
        "path_template_id": place.path_template.id,
        "path": destination.path_of(_target(destination, place, path)),
    }


def _place(destination: OffloadDestination, take: Take) -> Place | None:
    """The take's place at a destination. A drive without a path of its own follows the first."""
    if destination.storage_root_id is not None:
        roots = {place.path_template.storage_root.id: place for place in take.places}
        return roots.get(destination.storage_root_id)
    if destination.path_template_id is not None:
        own = {place.path_template.id: place for place in take.drive_places}
        return own.get(destination.path_template_id)
    return next(iter(take.places), None)


def _target(destination: OffloadDestination, place: Place, path: str) -> str:
    """The file's path below the destination."""
    target = place.target(path) or path
    if destination.storage_root_id is None and not place.on_drive:
        return f"{location_folder(place.path_template.storage_root)}/{target}"
    return target
