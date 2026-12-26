"""Writing a committed plan's assets and card files (dev-docs/03 §2).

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
    CopyJob,
    CopyStatus,
    Offload,
    PlanState,
)
from wah_server.services.attempt_undo import REMEMBERED
from wah_server.services.card_assets import apply_decision, assets_by_name, put_clip, put_loose
from wah_server.services.plan_model import TAKEN, Plan, PlannedFile
from wah_server.services.staged_manifest import ManifestLine
from wah_server.services.verified_copies import follow_sources, forget_copies, update_files

BATCH = 1000
COPY_STATUS = {
    PlanState.PLANNED: CopyStatus.EXPECTED,
    PlanState.NOT_PLANNED: CopyStatus.NOT_PLANNED,
    PlanState.IN_PLACE: CopyStatus.PENDING_INDEX,
    PlanState.WAITING: CopyStatus.WAITING,
}
CLIP_STATUS = {
    PlanState.PLANNED: AssetStatus.REGISTERED,
    PlanState.NOT_PLANNED: AssetStatus.NOT_PLANNED,
    PlanState.IN_PLACE: AssetStatus.REGISTERED,
    PlanState.WAITING: AssetStatus.REGISTERED,
}


@dataclass(frozen=True)
class _Known:
    """What an earlier attempt recorded about a card file."""

    id: int
    size_bytes: int | None
    source_mtime: str | None
    copy_status: CopyStatus | None
    checksum_algo: str | None
    checksum: str | None
    attempt: int
    before_attempt: dict[str, Any] | None
    now: dict[str, Any]  # its plan and result, by column


def write_plan(
    db: Session,
    offload: Offload,
    plan: Plan,
    manifest: dict[str, ManifestLine],
    takes: dict[str | None, CopyJob],
) -> Counter[PlanState]:
    """Create or update the assets and card files the plan describes; `takes` has the copy job
    per workflow. Returns how many files are in each state."""
    known = assets_by_name(db, offload)
    rows: list[dict[str, Any]] = []
    for planned in plan.clips:
        clip = put_clip(db, offload, known, planned.group)
        apply_decision(clip, planned.decision)
        clip.status = CLIP_STATUS[planned.decision.state]
        db.flush()
        rows += [_file_row(offload, manifest[f.path], f, clip.id, takes) for f in planned.files()]
    if plan.loose:
        loose = put_loose(db, offload)
        loose.asset_type = plan.loose[0].asset_type
        rows += [_file_row(offload, manifest[f.path], f, loose.id, takes) for f in plan.loose]
    _upsert_files(db, offload, rows)
    return Counter(row["plan_state"] for row in rows)


def _file_row(
    offload: Offload,
    line: ManifestLine,
    file: PlannedFile,
    asset_id: int,
    takes: dict[str | None, CopyJob],
) -> dict[str, Any]:
    name = line.path.rsplit("/", 1)[-1]
    decision = file.decision
    return {
        "project_id": offload.project_id,
        "offload_id": offload.id,
        "attempt": offload.attempt,
        "asset_id": asset_id,
        "card_relative_path": line.path,
        "relative_path": file.target,
        "filename": name,
        "extension": name.rsplit(".", 1)[-1].lower() if "." in name else "",
        "role": file.role,
        "asset_type_id": file.asset_type.id if file.asset_type else None,
        "plan_state": decision.state,
        "copy_job_id": takes[decision.workflow].id if decision.state in TAKEN else None,
        "path_template_id": decision.path_template.id if decision.path_template else None,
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
        forget_copies(db, [r["_id"] for r in reused if r.pop("_changed")])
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
        AssetFile.before_attempt,
    )
    remembered = [getattr(AssetFile, name) for name in REMEMBERED]
    on_card = AssetFile.card_relative_path.is_not(None)
    rows = db.execute(
        select(*columns, *remembered).where(AssetFile.offload_id == offload.id, on_card)
    )
    return {str(path): _known(*values) for path, *values in rows}


def _known(*values: Any) -> _Known:
    *details, before = values[:7]
    now: dict[str, Any] = dict(zip(REMEMBERED, values[7:], strict=True))
    return _Known(*details, attempt=now["attempt"], before_attempt=before, now=now)


def _reused(old: _Known, new: dict[str, Any]) -> dict[str, Any]:
    """The new row for a known file; its checksum only holds while the file is the same."""
    same = (old.size_bytes, old.source_mtime) == (new["size_bytes"], new["source_mtime"])
    row = {
        **new,
        "_id": old.id,
        "_changed": not same,
        "checksum": old.checksum if same else None,
        "checksum_algo": old.checksum_algo if same else None,
        "before_attempt": _before(old, new["attempt"], same=same),
    }
    if same and old.copy_status is CopyStatus.INDEXED and new["plan_state"] is PlanState.IN_PLACE:
        row["copy_status"] = CopyStatus.INDEXED
    return row


def _before(old: _Known, attempt: int, *, same: bool) -> dict[str, Any] | None:
    """What to go back to if this attempt is withdrawn; nothing if the file changed since."""
    if old.attempt == attempt:
        return old.before_attempt
    return old.now if same else None


def _batches(rows: list[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    for start in range(0, len(rows), BATCH):
        yield rows[start : start + BATCH]
