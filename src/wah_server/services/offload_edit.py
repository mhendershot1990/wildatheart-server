"""Changing a registering offload before its commit, so a missing value never means
registering the card again (dev-docs/03 §2)."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor, Principal
from wah_server.errors import AppError
from wah_server.models import MediaFile, Offload, OffloadLayout, Roll
from wah_server.schemas.offloads import OffloadUpdate
from wah_server.schemas.rolls import RollUpdate
from wah_server.services import audit, rolls
from wah_server.services.offload_register import get_registering
from wah_server.services.plan_overrides import ensure_usable
from wah_server.services.project_guard import ensure_active

AUDITED = ["roll_name", "camera_uuid", "shoot_day_uuid", "layout", "as_is_folder"]
ROLL_KEYS = ("camera_uuid", "shoot_day_uuid")


def _counts(offload: Offload) -> dict[str, Any]:
    """The audited fields, with the exclusion and override lists as sizes."""
    return {
        **audit.snapshot(offload, AUDITED),
        "exclude": len(offload.excluded_paths),
        "profile_overrides": offload.profile_overrides,
    }


def update_offload(db: Session, principal: Principal, uuid: str, data: OffloadUpdate) -> Offload:
    """Rename its roll, set camera/day, change layout, folder, exclusions or overrides."""
    offload = get_registering(db, uuid)
    ensure_active(offload.project)
    changes = data.model_dump(exclude_unset=True)
    before = _counts(offload)
    if "roll_name" in changes:
        _rename_roll(db, principal.actor, offload, changes["roll_name"])
    roll_changes = {k: changes[k] for k in ROLL_KEYS if k in changes}
    if roll_changes:
        rolls.update_roll(db, principal.actor, offload.roll.uuid, RollUpdate(**roll_changes), None)
    if "layout" in changes:
        offload.layout = changes["layout"]
    if "as_is_folder" in changes:
        offload.as_is_folder = changes["as_is_folder"]
    if "exclude" in changes:
        offload.excluded_paths = changes["exclude"]
    if "profile_overrides" in changes:
        offload.profile_overrides = changes["profile_overrides"]
    _ensure_folder_fits_layout(offload)
    ensure_usable(db, offload.project, offload.layout, offload.profile_overrides)
    db.flush()
    after = _counts(offload)
    audit.record(db, principal.actor, "offload.update", offload, audit.diff(before, after))
    return offload


def _ensure_folder_fits_layout(offload: Offload) -> None:
    if offload.layout is OffloadLayout.RULES and offload.as_is_folder is not None:
        raise AppError(422, "as_is_folder_needs_as_is", "as_is_folder needs layout as_is.")


def _rename_roll(db: Session, actor: Actor, offload: Offload, name: str) -> None:
    """Only a roll this offload created (no other offloads, no files) can be renamed."""
    roll = offload.roll
    if name == roll.name:
        return
    others = db.scalar(
        select(func.count()).where(Offload.roll_id == roll.id, Offload.id != offload.id)
    )
    files = db.scalar(select(func.count()).where(MediaFile.roll_id == roll.id))
    if others or files:
        raise AppError(
            409,
            "roll_not_renamable",
            f"Roll {roll.name} already has other offloads; register a new offload instead.",
            {"roll": roll.uuid},
        )
    taken = select(Roll.id).where(Roll.project_id == roll.project_id, Roll.name == name)
    if db.scalar(taken) is not None:
        raise AppError(409, "roll_name_taken", f"Roll {name} already exists in this project.")
    change = audit.Change(before={"name": roll.name}, after={"name": name})
    roll.name = name
    db.flush()
    audit.record(db, actor, "roll.update", roll, change)
