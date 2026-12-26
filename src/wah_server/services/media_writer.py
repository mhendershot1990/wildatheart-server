"""Writing a committed plan's assets and card files (dev-docs/03 §2 steps 4-5).

Files go in with batched Core inserts/updates: a 250k-file card must not become 250k ORM
objects. When the card was offloaded before, its known files are updated in place, and
files that haven't changed on the card keep their checksum and verified copies.
"""

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.models import (
    AssetFile,
    AssetStatus,
    CopyStatus,
    FileRole,
    Offload,
    PlanState,
)
from wah_server.services.card_assets import clips_by_name, put_clip, put_loose
from wah_server.services.copy_plan import Decision, Plan, target_path
from wah_server.services.staged_manifest import ManifestLine
from wah_server.services.verified_copies import follow_sources, forget_copies, update_files

BATCH = 1000
COPY_STATUS = {
    PlanState.PLANNED: CopyStatus.EXPECTED,
    PlanState.NOT_PLANNED: CopyStatus.NOT_PLANNED,
    PlanState.IN_PLACE: CopyStatus.PENDING_INDEX,
}
CLIP_STATUS = {
    PlanState.PLANNED: AssetStatus.REGISTERED,
    PlanState.NOT_PLANNED: AssetStatus.NOT_PLANNED,
    PlanState.IN_PLACE: AssetStatus.REGISTERED,
}


@dataclass(frozen=True)
class Written:
    clips: int
    by_state: Counter[PlanState]
    planned_files: int
    planned_bytes: int


@dataclass(frozen=True)
class _Known:
    """What an earlier attempt recorded about a card file."""

    id: int
    size_bytes: int | None
    source_mtime: str | None
    copy_status: CopyStatus | None
    checksum_algo: str | None
    checksum: str | None


def write_plan(
    db: Session,
    offload: Offload,
    plan: Plan,
    manifest: dict[str, ManifestLine],
    loose_roles: dict[str, FileRole],
) -> Written:
    """Create or update the assets and card files the plan describes."""
    known = clips_by_name(db, offload)
    rows: list[dict[str, Any]] = []
    for group, decision in plan.clips:
        clip = put_clip(db, offload, known, group, decision.asset_type.id)
        clip.status = CLIP_STATUS[decision.state]
        db.flush()
        rows += [
            _file_row(offload, manifest[p], role, decision, clip.id) for p, role in group.members
        ]
    if plan.loose:
        loose_id = put_loose(db, offload).id
        rows += [
            _file_row(offload, manifest[p], loose_roles.get(p, FileRole.OTHER), d, loose_id)
            for p, d in plan.loose.items()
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


def _file_row(
    offload: Offload, line: ManifestLine, role: FileRole, decision: Decision, asset_id: int
) -> dict[str, Any]:
    name = line.path.rsplit("/", 1)[-1]
    planned = decision.state is PlanState.PLANNED
    target = target_path(decision.folder, line.path) if planned else None
    return {
        "project_id": offload.project_id,
        "offload_id": offload.id,
        "attempt": offload.attempt,
        "asset_id": asset_id,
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
    existing = _existing(db, offload)
    fresh = [r for r in rows if r["card_relative_path"] not in existing]
    reused = [
        _reused(existing[r["card_relative_path"]], r)
        for r in rows
        if r["card_relative_path"] in existing
    ]
    if reused:
        forget_copies(db, [r["_id"] for r in reused if r["checksum"] is None])
        # Clear the old places first: two files may be swapping theirs.
        update_files(db, [{"_id": r["_id"], "relative_path": None} for r in reused])
        update_files(db, reused)
        follow_sources(db, offload)
    for batch in _batches(fresh):
        now = utcnow()
        db.execute(insert(AssetFile), [{**r, "created_at": now, "updated_at": now} for r in batch])


def _existing(db: Session, offload: Offload) -> dict[str, _Known]:
    columns = (
        AssetFile.card_relative_path,
        AssetFile.id,
        AssetFile.size_bytes,
        AssetFile.source_mtime,
        AssetFile.copy_status,
        AssetFile.checksum_algo,
        AssetFile.checksum,
    )
    on_card = AssetFile.card_relative_path.is_not(None)
    rows = db.execute(select(*columns).where(AssetFile.offload_id == offload.id, on_card))
    return {
        str(path): _Known(file_id, size, mtime, status, algo, checksum)
        for path, file_id, size, mtime, status, algo, checksum in rows
    }


def _reused(old: _Known, new: dict[str, Any]) -> dict[str, Any]:
    """The new row for a known file; its checksum only holds while the file is the same."""
    same = (old.size_bytes, old.source_mtime) == (new["size_bytes"], new["source_mtime"])
    row = {
        **new,
        "_id": old.id,
        "checksum": old.checksum if same else None,
        "checksum_algo": old.checksum_algo if same else None,
    }
    if same and old.copy_status is CopyStatus.INDEXED and new["plan_state"] is PlanState.IN_PLACE:
        row["copy_status"] = CopyStatus.INDEXED
    return row


def _batches(rows: list[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    for start in range(0, len(rows), BATCH):
        yield rows[start : start + BATCH]
