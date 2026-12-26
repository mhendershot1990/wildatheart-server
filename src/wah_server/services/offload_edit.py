"""Changing a registering offload before its commit, so a missing value never means
registering the card again (dev-docs/03 §2)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor, Principal
from wah_server.errors import AppError
from wah_server.models import AssetFile, Offload
from wah_server.schemas.offloads import OffloadUpdate
from wah_server.schemas.rolls import RollUpdate
from wah_server.services import audit, rolls
from wah_server.services.offload_commit import read_copy_rows, read_tags
from wah_server.services.plan_tags import ensure_usable, stored
from wah_server.services.project_guard import ensure_active
from wah_server.services.staged_manifest import get_registering
from wah_server.services.workflows import usable_workflow

AUDITED = ["name", "camera_uuid", "shoot_day_uuid", "workflow_uuid", "copy_rows"]
ROLL_KEYS = ("camera_uuid", "shoot_day_uuid")


def _counts(offload: Offload) -> dict[str, Any]:
    """The audited fields, with the exclusion list as its size."""
    return {
        **audit.snapshot(offload, AUDITED),
        "exclude": len(offload.excluded_paths),
        "tags": offload.tags,
    }


def update_offload(db: Session, principal: Principal, uuid: str, data: OffloadUpdate) -> Offload:
    """Rename its roll, set camera/day, change workflow, copy rows, exclusions or tags."""
    offload = get_registering(db, uuid)
    ensure_active(offload.project)
    changes = data.model_dump(exclude_unset=True)
    before = _counts(offload)
    if "roll_name" in changes:
        _rename_roll(db, principal.actor, offload, changes["roll_name"])
    roll_changes = {k: changes[k] for k in ROLL_KEYS if k in changes}
    if roll_changes:
        rolls.update_roll(db, principal.actor, offload.uuid, RollUpdate(**roll_changes), None)
    if "workflow" in changes:
        offload.workflow = usable_workflow(db, offload.project, changes["workflow"])
    if data.copy_rows is not None:
        offload.copy_rows = [row.model_dump(mode="json") for row in data.copy_rows]
    if "exclude" in changes:
        offload.excluded_paths = changes["exclude"]
    if data.tags is not None:
        offload.tags = stored(data.tags)
    ensure_usable(db, offload.project, read_tags(offload), read_copy_rows(offload))
    db.flush()
    after = _counts(offload)
    audit.record(db, principal.actor, "offload.update", offload, audit.diff(before, after))
    return offload


def _rename_roll(db: Session, actor: Actor, offload: Offload, name: str) -> None:
    """Only a card nothing is known about yet (first attempt, no files) can be renamed."""
    if name == offload.name:
        return
    files = select(AssetFile.id).where(AssetFile.offload_id == offload.id).limit(1)
    if offload.attempt > 1 or db.scalar(files) is not None:
        raise AppError(
            409,
            "roll_not_renamable",
            f"Roll {offload.name} was offloaded before; register a new offload instead.",
            {"roll": offload.uuid},
        )
    taken = select(Offload.id).where(Offload.project_id == offload.project_id, Offload.name == name)
    if db.scalar(taken) is not None:
        raise AppError(409, "roll_name_taken", f"Roll {name} already exists in this project.")
    change = audit.Change(before={"name": offload.name}, after={"name": name})
    offload.name = name
    db.flush()
    audit.record(db, actor, "roll.update", offload, change)
