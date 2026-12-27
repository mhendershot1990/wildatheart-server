"""Files that would land in the same place (dev-docs/03 Copy plans)."""

import unicodedata
from collections import defaultdict
from collections.abc import Iterator
from itertools import batched, chain

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from wah_server.errors import AppError
from wah_server.models import AssetFile, Project
from wah_server.services.file_places import holds_its_place
from wah_server.services.plan_model import TAKEN, Place, Plan, PlannedFile
from wah_server.services.plan_summary import parent_folders

MAX_CONFLICTS = 20
CHUNK = 500  # SQLite caps the number of bound parameters

# A location, or a job's drives, and the path there as a Mac compares it.
type Spot = tuple[str, str]


def conflicting_targets(
    db: Session, project: Project, offload_id: int | None, plan: Plan
) -> list[str]:
    """Targets that two of the plan's files share, or that another file has (the first 20).
    Upper and lower case count as the same, as on a Mac drive."""
    targets: dict[Spot, str] = {}
    clash: set[str] = set()
    for spot, shown in chain.from_iterable(targets_of(file) for file in plan.files()):
        if spot in targets:
            clash.add(targets[spot])
        targets.setdefault(spot, shown)
    folders = ((root, folder) for root, name in targets for folder in parent_folders(name))
    clash |= {targets[spot] for spot in folders if spot in targets}
    moving = {file.path for file in plan.files() if file.decision.state in TAKEN}
    taken = _taken(db, project, offload_id, moving)
    for spot in chain(taken, _taken_by_others(db, project, plan)):
        if spot in targets:
            clash.add(targets[spot])
    return sorted(clash)[:MAX_CONFLICTS]


def targets_of(file: PlannedFile) -> Iterator[tuple[Spot, str]]:
    """Everywhere a file goes, and how to show it."""
    for take in file.decision.takes:
        for place in take.places + take.drive_places:
            target = place.target(file.path)
            if target is not None:
                root, label = _root(place, take.workflow)
                yield (root, _same_on_disk(target)), f"{label}/{target}"


def _root(place: Place, workflow: str | None) -> tuple[str, str]:
    """What tells its location, or its job's drives, from the others; and its label."""
    if place.on_drive:
        return f"drive:{workflow}:{place.path_template.key}", "Shuttle"
    root = place.path_template.storage_root
    return str(root.id), root.label


def _taken(
    db: Session, project: Project, offload_id: int | None, moving: set[str]
) -> Iterator[Spot]:
    """Places on locations that a file of the project has or will get, except of the offload's
    own files that this plan copies again."""
    source = aliased(AssetFile)
    rows = db.execute(
        select(
            AssetFile.storage_root_id,
            AssetFile.path,
            AssetFile.offload_id,
            source.card_relative_path,
        )
        .outerjoin(source, AssetFile.source_file_id == source.id)
        .where(
            AssetFile.project_id == project.id,
            AssetFile.storage_root_id.is_not(None),
            AssetFile.path.is_not(None),
            holds_its_place(),
        )
        .execution_options(yield_per=5000)
    )
    for root_id, path, owner, card_path in rows:
        if owner is None or owner != offload_id or card_path not in moving:
            yield str(root_id), _same_on_disk(path or "")


def _taken_by_others(db: Session, project: Project, plan: Plan) -> Iterator[Spot]:
    """The plan's places that a file of another project has: they can only meet outside the
    project folder."""
    outside: dict[int, set[str]] = defaultdict(set)
    for file in plan.files():
        for place in (place for take in file.decision.takes for place in take.places):
            root, target = place.path_template.storage_root, place.target(file.path)
            if target and project.relative(root.key, target) == target:
                outside[root.id].add(target)
    for root_id, paths in outside.items():
        for chunk in batched(sorted(paths), CHUNK, strict=False):
            here = (AssetFile.storage_root_id == root_id) & AssetFile.path.in_(chunk)
            elsewhere = AssetFile.project_id != project.id
            for path in db.scalars(
                select(AssetFile.path).where(here, elsewhere, holds_its_place())
            ):
                yield str(root_id), _same_on_disk(path or "")


def _same_on_disk(path: str) -> str:
    return unicodedata.normalize("NFC", path).casefold()


def refuse_conflicts(db: Session, project: Project, offload_id: int, plan: Plan) -> None:
    """Two files may never be planned to the same path: 409."""
    clash = conflicting_targets(db, project, offload_id, plan)
    if clash:
        raise AppError(
            409,
            "plan_target_conflict",
            "Some files would land in the same place as another file.",
            {"paths": clash},
        )
