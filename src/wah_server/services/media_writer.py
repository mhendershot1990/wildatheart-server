"""Writing a committed plan's clips and media files (dev-docs/03 §2 steps 4-5).

Media files go in with batched Core inserts/updates: a 250k-file card must not become
250k ORM objects. On a re-offload, existing rows (same roll and card path) are reset.
"""

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import bindparam, insert, select, update
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.models import (
    Clip,
    ClipStatus,
    CopyStatus,
    FileRole,
    ManifestLine,
    MediaFile,
    Offload,
    PlanState,
)
from wah_server.services.clip_grouping import RULE_VERSION, ClipGroup
from wah_server.services.copy_plan import Decision, Plan

BATCH = 1000
COPY_STATUS = {
    PlanState.PLANNED: CopyStatus.EXPECTED,
    PlanState.NOT_PLANNED: CopyStatus.NOT_PLANNED,
    PlanState.IN_PLACE: CopyStatus.PENDING_INDEX,
}
CLIP_STATUS = {
    PlanState.PLANNED: ClipStatus.REGISTERED,
    PlanState.NOT_PLANNED: ClipStatus.NOT_PLANNED,
    PlanState.IN_PLACE: ClipStatus.REGISTERED,
}


@dataclass(frozen=True)
class Written:
    clips: int
    by_state: Counter[PlanState]
    planned_files: int
    planned_bytes: int


def write_plan(
    db: Session,
    offload: Offload,
    plan: Plan,
    manifest: dict[str, ManifestLine],
    loose_roles: dict[str, FileRole],
) -> Written:
    """Create/reset the clips and media files the plan describes."""
    rows: list[dict[str, Any]] = []
    for group, decision in plan.clips:
        clip = _clip(db, offload, group, decision)
        rows += [
            _file_row(offload, manifest[p], role, decision, clip.id) for p, role in group.members
        ]
    grouped = {p for group, _ in plan.clips for p, _ in group.members}
    loose = [p for p in manifest if p not in grouped]
    rows += [
        _file_row(offload, manifest[p], loose_roles.get(p, FileRole.OTHER), plan.loose, None)
        for p in loose
    ]
    _upsert_files(db, offload, rows)
    states = Counter(row["plan_state"] for row in rows)
    planned = [r for r in rows if r["plan_state"] is PlanState.PLANNED]
    return Written(
        clips=len(plan.clips),
        by_state=states,
        planned_files=len(planned),
        planned_bytes=sum(r["size_bytes"] for r in planned),
    )


def _clip(db: Session, offload: Offload, group: ClipGroup, decision: Decision) -> Clip:
    clip = db.scalar(
        select(Clip).where(Clip.roll_id == offload.roll_id, Clip.clip_name == group.name)
    )
    if clip is None:
        clip = Clip(project_id=offload.project_id, roll_id=offload.roll_id, clip_name=group.name)
        db.add(clip)
    clip.grouping_rule = group.rule
    clip.rule_version = RULE_VERSION
    clip.status = CLIP_STATUS[decision.state]
    db.flush()
    return clip


def _file_row(
    offload: Offload, line: ManifestLine, role: FileRole, decision: Decision, clip_id: int | None
) -> dict[str, Any]:
    name = line.path.rsplit("/", 1)[-1]
    target = f"{decision.folder}/{line.path}" if decision.state is PlanState.PLANNED else None
    return {
        "project_id": offload.project_id,
        "roll_id": offload.roll_id,
        "offload_id": offload.id,
        "clip_id": clip_id,
        "card_relative_path": line.path,
        "relative_path": target,
        "filename": name,
        "extension": name.rsplit(".", 1)[-1].lower() if "." in name else "",
        "role": role,
        "asset_type_id": decision.asset_type.id,
        "plan_state": decision.state,
        "copy_rule_id": decision.rule.id if decision.rule else None,
        "path_profile_id": decision.profile.id if decision.profile else None,
        "size_bytes": line.size_bytes,
        "source_mtime": line.mtime,
        "copy_status": COPY_STATUS[decision.state],
    }


def _upsert_files(db: Session, offload: Offload, rows: list[dict[str, Any]]) -> None:
    existing = dict(
        db.execute(
            select(MediaFile.card_relative_path, MediaFile.id).where(
                MediaFile.roll_id == offload.roll_id
            )
        ).all()
    )
    fresh = [r for r in rows if r["card_relative_path"] not in existing]
    for batch in _batches(fresh):
        now = utcnow()
        db.execute(insert(MediaFile), [{**r, "created_at": now, "updated_at": now} for r in batch])
    reused = [
        {**r, "_id": existing[r["card_relative_path"]]}
        for r in rows
        if r["card_relative_path"] in existing
    ]
    if not reused:
        return
    stmt = (
        update(MediaFile)
        .where(MediaFile.id == bindparam("_id"))
        .values({k: bindparam(k) for k in reused[0] if k != "_id"})
        .execution_options(synchronize_session=False)
    )
    for batch in _batches(reused):
        db.connection().execute(stmt, batch)


def _batches(rows: list[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    for start in range(0, len(rows), BATCH):
        yield rows[start : start + BATCH]
