"""Offloading a card again: the same offload row, as its next attempt (dev-docs/03 §2).

What earlier attempts verified stays recorded. If the new attempt is withdrawn before
anything was copied, the offload goes back to how the last finished attempt left it.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import (
    IssueKind,
    Offload,
    OffloadStatus,
    Workstation,
)
from wah_server.services.attempt_undo import put_files_back
from wah_server.services.copy_job_setup import drop_jobs
from wah_server.services.copy_job_status import SETTLED, recompute_offload
from wah_server.services.issues import auto_clear
from wah_server.services.job_files import forget_planned
from wah_server.services.staged_manifest import discard_manifest

S = OffloadStatus
# Being set up on one workstation; another can take over once it has gone quiet this long.
SETTING_UP = {S.REGISTERING, S.PENDING}
HELD_FOR = timedelta(minutes=30)
COPYING_NOW = {S.QUEUED, S.COPYING, S.SUSPENDED, S.RECONCILING}
WITHDRAWN = 0  # the attempt number of jobs that never counted
KEPT = (
    "attempt",
    "workstation_id",
    "started_by_user_id",
    "source_root",
    "is_reoffload",
    "expected_file_count",
    "expected_bytes",
    "copy_rows",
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
        drop_jobs(db, offload)
    else:
        if offload.status not in SETTLED:
            withdraw(db, offload)
        offload.previous_attempt = _remember(offload) if offload.status in SETTLED else None
        for job in offload.jobs:
            if job.status not in SETTLED:
                job.status = S.CANCELED
                forget_planned(db, job)
        offload.attempt += 1
        offload.committed_at = None
        auto_clear(db, offload, CLEARED)
        recompute_offload(offload)
    discard_manifest(db, offload)


def withdraw(db: Session, offload: Offload) -> bool:
    """Undo an attempt that never copied anything; False if there is nothing to go back to."""
    kept = offload.previous_attempt
    jobs = offload.jobs
    ran = any(job.started_at or any(d.state for d in job.destinations) for job in jobs)
    if kept is None or ran:
        return False
    auto_clear(db, offload, CLEARED)
    put_files_back(db, offload, kept["attempt"])
    for job in jobs:
        forget_planned(db, job)
        job.attempt = WITHDRAWN
        job.status = S.CANCELED
    for name in KEPT:
        setattr(offload, name, kept[name])
    committed = kept["committed_at"]
    offload.committed_at = datetime.fromisoformat(committed) if committed else None
    offload.previous_attempt = None
    db.flush()
    recompute_offload(offload)  # the old jobs' result again
    return True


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
    if any(job.status in COPYING_NOW for job in offload.jobs):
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
    committed = offload.committed_at
    return {
        **{name: getattr(offload, name) for name in KEPT},
        "committed_at": committed.isoformat() if committed else None,
    }
