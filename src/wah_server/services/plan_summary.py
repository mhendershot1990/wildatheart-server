"""What a plan copies where, and which of its targets clash."""

import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import AssetFile, PlanAction, PlanSource, PlanState
from wah_server.schemas.copy_preview import PlanFolder, PlanTag
from wah_server.services.plan_model import Plan

ACTIONS = {
    PlanState.PLANNED: PlanAction.COPY,
    PlanState.NOT_PLANNED: PlanAction.SKIP,
    PlanState.IN_PLACE: PlanAction.IN_PLACE,
}
MAX_CONFLICTS = 20

type FolderKey = tuple[PlanAction, str | None, str | None, PlanSource | None, str | None]


def folder_summary(plan: Plan, sizes: dict[str, int]) -> list[PlanFolder]:
    """Files and bytes per action, asset type and target folder."""
    files: Counter[FolderKey] = Counter()
    size: Counter[FolderKey] = Counter()
    for file in plan.files():
        decision = file.decision
        key = (
            ACTIONS[decision.state],
            file.asset_type.key if file.asset_type else None,
            decision.path_template.key if decision.path_template else None,
            decision.source,
            decision.folder,
        )
        files[key] += 1
        size[key] += sizes[file.path]
    return [
        PlanFolder(
            action=key[0],
            asset_type=key[1],
            path_template=key[2],
            source=key[3],
            target_folder=key[4],
            file_count=files[key],
            bytes=size[key],
        )
        for key in sorted(files, key=str)
    ]


def tag_summary(plan: Plan, sizes: dict[str, int]) -> list[PlanTag]:
    """What each tagged path covers and where it goes, by path."""
    tags: dict[str, PlanTag] = {}
    for file in plan.files():
        path = file.decision.tag_path
        if path is None:
            continue
        tag = tags.setdefault(path, PlanTag(path=path, target_folders=[], file_count=0, bytes=0))
        tag.file_count += 1
        tag.bytes += sizes[file.path]
        folder = file.decision.folder
        if folder is not None and folder not in tag.target_folders:
            tag.target_folders.append(folder)
    return [tags[path] for path in sorted(tags)]


def conflicting_targets(
    db: Session, project_id: int, offload_id: int | None, plan: Plan
) -> list[str]:
    """Targets that two of the plan's files share, or that another file of the project has
    (the first 20). Upper and lower case count as the same, as on a Mac drive."""
    targets: dict[str, str] = {}
    clash: set[str] = set()
    for file in plan.files():
        if file.target is None:
            continue
        name = _same_on_disk(file.target)
        if name in targets:
            clash.add(targets[name])
        targets.setdefault(name, file.target)
    clash |= {targets[d] for name in targets for d in _folders(name) if d in targets}
    sources = {file.path for file in plan.files()}
    for taken in _taken(db, project_id, offload_id, sources):
        if (name := _same_on_disk(taken)) in targets:
            clash.add(targets[name])
    return sorted(clash)[:MAX_CONFLICTS]


def _taken(
    db: Session, project_id: int, offload_id: int | None, replaced: set[str]
) -> Iterator[str]:
    """Places used in the project, except by the offload's own files being planned again."""
    rows = db.execute(
        select(AssetFile.relative_path, AssetFile.offload_id, AssetFile.card_relative_path)
        .where(AssetFile.project_id == project_id, AssetFile.relative_path.is_not(None))
        .execution_options(yield_per=5000)
    )
    for target, owner, source in rows:
        if owner is None or owner != offload_id or source not in replaced:
            yield str(target)


def _same_on_disk(path: str) -> str:
    return unicodedata.normalize("NFC", path).casefold()


def refuse_conflicts(db: Session, project_id: int, offload_id: int, plan: Plan) -> None:
    """Two files may never be planned to the same path: 409."""
    clash = conflicting_targets(db, project_id, offload_id, plan)
    if clash:
        raise AppError(
            409,
            "plan_target_conflict",
            "Some files would land in the same place as another file.",
            {"paths": clash},
        )


def untagged_paths(plan: Plan) -> list[str]:
    """What still needs a tag; only a skipped file can do without."""
    files = [f for f in plan.files() if f.decision.state is not PlanState.NOT_PLANNED]
    return whole_folders([f.path for f in files if f.asset_type is None], [f.path for f in files])


def whole_folders(paths: Iterable[str], among: Iterable[str]) -> list[str]:
    """These files, but a folder instead when all of its files (of `among`) are in there."""
    paths = list(paths)
    total, inside = _per_folder(among), _per_folder(paths)
    return sorted(
        {next((d for d in _folders(path) if inside[d] == total[d]), path) for path in paths}
    )


def _per_folder(paths: Iterable[str]) -> Counter[str]:
    return Counter(folder for path in paths for folder in _folders(path))


def _folders(path: str) -> Iterator[str]:
    """`a/b/c.mov` → `a`, `a/b`."""
    parts = path.split("/")
    return ("/".join(parts[:i]) for i in range(1, len(parts)))
