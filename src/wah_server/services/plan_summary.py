"""What a plan copies where, and which of its targets are already taken."""

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import AssetFile, PlanAction, PlanSource, PlanState
from wah_server.schemas.copy_preview import PlanFolder, PlanOverride
from wah_server.services.copy_plan import Plan, plan_files, target_path

ACTIONS = {
    PlanState.PLANNED: PlanAction.COPY,
    PlanState.NOT_PLANNED: PlanAction.SKIP,
    PlanState.IN_PLACE: PlanAction.IN_PLACE,
}
CHUNK = 500  # SQLite caps the number of bound parameters
MAX_CONFLICTS = 20

type FolderKey = tuple[PlanAction, str, str | None, PlanSource, str | None]


def folder_summary(plan: Plan, sizes: dict[str, int]) -> list[PlanFolder]:
    """Files and bytes per action, asset type and target folder."""
    files: Counter[FolderKey] = Counter()
    size: Counter[FolderKey] = Counter()
    for path, decision in plan_files(plan):
        profile = decision.profile.key if decision.profile else None
        key = (
            ACTIONS[decision.state],
            decision.asset_type.key,
            profile,
            decision.source,
            decision.folder,
        )
        files[key] += 1
        size[key] += sizes[path]
    out = []
    for key in sorted(files, key=str):
        action, asset_type, profile, source, folder = key
        out.append(
            PlanFolder(
                action=action,
                asset_type=asset_type,
                profile=profile,
                source=source,
                target_folder=folder,
                file_count=files[key],
                bytes=size[key],
            )
        )
    return out


def override_summary(plan: Plan, sizes: dict[str, int]) -> list[PlanOverride]:
    """What each override entry governs, by entry path."""
    return [
        PlanOverride(
            path=entry,
            profile=hit.decision.profile.key if hit.decision.profile else "",
            target_folder=hit.decision.folder,
            clip_count=hit.clips,
            file_count=len(hit.paths),
            bytes=sum(sizes[p] for p in hit.paths),
        )
        for entry, hit in sorted(plan.overridden.items())
    ]


def planned_targets(plan: Plan) -> list[str]:
    """Every planned file's path under the project root (unresolved folders left out)."""
    return [
        target_path(d.folder, path)
        for path, d in plan_files(plan)
        if d.state is PlanState.PLANNED and d.folder is not None
    ]


def conflicting_targets(
    db: Session, project_id: int, offload_id: int | None, targets: list[str]
) -> list[str]:
    """Targets already used in the project by another roll's files or a tool's (the first 20)."""
    clash: list[str] = []
    for start in range(0, len(targets), CHUNK):
        stmt = select(AssetFile.relative_path).where(
            AssetFile.project_id == project_id,
            AssetFile.relative_path.in_(targets[start : start + CHUNK]),
        )
        if offload_id is not None:
            stmt = stmt.where(AssetFile.offload_id.is_distinct_from(offload_id))
        clash += [p for p in db.scalars(stmt.limit(MAX_CONFLICTS)) if p is not None]
        if len(clash) >= MAX_CONFLICTS:
            break
    return sorted(clash)[:MAX_CONFLICTS]


def refuse_conflicts(db: Session, project_id: int, offload_id: int, plan: Plan) -> None:
    """Two files (e.g. from two cards) may never be planned to the same path: 409."""
    clash = conflicting_targets(db, project_id, offload_id, planned_targets(plan))
    if clash:
        raise AppError(
            409,
            "plan_target_conflict",
            "Some planned paths are already used by another roll's files.",
            {"paths": clash},
        )
