"""Offloading a card again: the same offload row, as its next attempt (dev-docs/03 §2).

What earlier attempts verified stays recorded. If the new attempt is withdrawn before
anything was copied, the offload goes back to how the last finished attempt left it.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    AssetFile,
    IssueKind,
    Offload,
    OffloadDestination,
    OffloadLayout,
    OffloadStatus,
    Workstation,
)
from wah_server.services import event_feed
from wah_server.services.issues import auto_clear
from wah_server.services.offload_status import transition
from wah_server.services.staged_manifest import discard_manifest

S = OffloadStatus
SETTLED = {S.COMPLETED, S.COMPLETED_WITH_WARNINGS, S.FAILED, S.CANCELED}
# Being set up on one workstation; another can take over once it has gone quiet this long.
SETTING_UP = {S.REGISTERING, S.PENDING}
HELD_FOR = timedelta(minutes=30)
COPYING_NOW = {S.QUEUED, S.COPYING, S.SUSPENDED, S.RECONCILING}
TIMES = ("committed_at", "started_at", "completed_at", "last_event_at")
KEPT = (
    "attempt",
    "past_copy_job_ids",
    "workstation_id",
    "started_by_user_id",
    "source_root",
    "is_reoffload",
    "expected_file_count",
    "expected_bytes",
    "planned_file_count",
    "planned_bytes",
    "copy_job_id",
    "copyd_version",
    "template_id",
    "as_is_folder",
    "excluded_paths",
    "tags",
)
# About the last attempt's run only; what it left unverified keeps its own issues.
CLEARED = {
    IssueKind.TRANSFER_CANCELED,
    IssueKind.EVENT_SPOOLED_LATE,
    IssueKind.NOT_STARTED,
    IssueKind.STALLED,
}


def reopen(db: Session, offload: Offload, station: Workstation, *, confirmed: bool) -> None:
    """Start the card's next attempt; one that is still registering just starts over."""
    _ensure_not_held(db, offload, station)
    _ensure_reopenable(offload, confirmed=confirmed)
    if offload.status is S.REGISTERING:
        _drop_destinations(db, offload)
    else:
        if offload.status not in SETTLED:
            withdraw(db, offload)
        offload.previous_attempt = _remember(offload) if offload.status in SETTLED else None
        forget_copy_job(offload)
        transition(offload, S.REGISTERING)
        offload.attempt += 1
        offload.planned_file_count = offload.planned_bytes = 0
        for name in TIMES:
            setattr(offload, name, None)
        auto_clear(db, offload, CLEARED)
    discard_manifest(db, offload)


def withdraw(db: Session, offload: Offload) -> bool:
    """Undo an attempt that never copied anything; False if there is nothing to go back to."""
    kept = offload.previous_attempt
    ran = offload.started_at is not None or any(d.state for d in offload.destinations)
    if kept is None or ran:
        return False
    auto_clear(db, offload, CLEARED)
    _drop_destinations(db, offload)
    db.execute(
        update(AssetFile)
        .where(AssetFile.offload_id == offload.id, AssetFile.attempt == offload.attempt)
        .values(attempt=kept["attempt"])
    )
    past = [*kept["past_copy_job_ids"], *([offload.copy_job_id] if offload.copy_job_id else [])]
    for name in KEPT:
        setattr(offload, name, kept[name])
    for name in TIMES:
        setattr(offload, name, datetime.fromisoformat(kept[name]) if kept[name] else None)
    offload.past_copy_job_ids = past
    offload.layout = OffloadLayout(kept["layout"])
    offload.status = OffloadStatus(kept["status"])  # not a step forward: the old result again
    offload.previous_attempt = None
    db.flush()
    event_feed.offload_changed(offload)
    return True


def forget_copy_job(offload: Offload, job_id: str | None = None) -> None:
    """Ignore whatever this wah-copyd job (default: the current one) still sends."""
    job_id = job_id or offload.copy_job_id
    if job_id and job_id not in offload.past_copy_job_ids:
        offload.past_copy_job_ids = [*offload.past_copy_job_ids, job_id]
    if job_id == offload.copy_job_id:
        offload.copy_job_id = None


def _ensure_not_held(db: Session, offload: Offload, station: Workstation) -> None:
    """Someone setting up this card on another workstation keeps their place."""
    if offload.status not in SETTING_UP or offload.workstation_id in {None, station.id}:
        return
    if utcnow() - offload.updated_at > HELD_FOR:
        return
    holder = db.get_one(Workstation, offload.workstation_id)
    raise AppError(
        409,
        "offload_in_progress",
        f"Roll {offload.name} is already being registered on {holder.display_name}. "
        "If this is a different card, give it another roll name.",
        {"roll": offload.uuid, "workstation": holder.uuid},
    )


def _ensure_reopenable(offload: Offload, *, confirmed: bool) -> None:
    if offload.status in COPYING_NOW:
        raise AppError(
            409,
            "offload_in_progress",
            f"Roll {offload.name} is being copied right now. Cancel that offload first.",
            {"roll": offload.uuid},
        )
    if offload.status is S.COMPLETED and not confirmed:
        raise AppError(
            409,
            "roll_already_offloaded",
            f"Roll {offload.name} already has a completed offload. "
            "Send reoffload=true to offload it again.",
            {"roll": offload.uuid},
        )


def _remember(offload: Offload) -> dict[str, Any]:
    times = {name: getattr(offload, name) for name in TIMES}
    return {
        **{name: getattr(offload, name) for name in KEPT},
        **{name: value.isoformat() if value else None for name, value in times.items()},
        "layout": offload.layout.value,
        "status": offload.status.value,
    }


def _drop_destinations(db: Session, offload: Offload) -> None:
    db.flush()
    db.execute(
        delete(OffloadDestination).where(
            OffloadDestination.offload_id == offload.id,
            OffloadDestination.offload_attempt == offload.attempt,
        )
    )
    db.expire(offload, ["all_destinations"])
