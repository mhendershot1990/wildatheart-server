"""Rolls (camera cards): the card's side of an offload — listing and camera/day assignment.

A card's status is derived from its files and is never edited here (dev-docs/03).
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.models import CardStatus, Offload, Project
from wah_server.schemas.rolls import RollUpdate
from wah_server.services import audit
from wah_server.services.common import PageRequest, ensure_version, get_by_uuid, paginate
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.project_guard import ensure_active
from wah_server.services.shoot_columns import (
    camera_columns,
    day_columns,
    put_on_card,
    shot_on,
    shot_with,
)

AUDITED_FIELDS = ["name", "camera_uuid", "shoot_day_uuid"]


@dataclass(frozen=True)
class RollFilters:
    status: CardStatus | None = None
    shoot_day_uuid: str | None = None
    camera_uuid: str | None = None


def list_rolls(
    db: Session, project_uuid: str, filters: RollFilters, page: PageRequest
) -> tuple[list[Offload], str | None]:
    """A project's rolls, newest first, optionally filtered by status, shoot day or camera."""
    project = get_by_uuid(db, Project, project_uuid)
    stmt = select(Offload).where(Offload.project_id == project.id)
    if filters.status is not None:
        stmt = stmt.where(Offload.card_status == filters.status)
    if filters.shoot_day_uuid is not None:
        day = next((d for d in DAYS.entries(project) if d.uuid == filters.shoot_day_uuid), None)
        stmt = stmt.where(shot_on(Offload, day))
    if filters.camera_uuid is not None:
        cameras = CAMERAS.entries(project)
        camera = next((c for c in cameras if c.uuid == filters.camera_uuid), None)
        stmt = stmt.where(shot_with(Offload, camera))
    return paginate(db, stmt, Offload, page)


def get_roll(db: Session, uuid: str) -> Offload:
    """One roll by uuid (its offload's uuid)."""
    return get_by_uuid(db, Offload, uuid)


def update_roll(
    db: Session, actor: Actor, uuid: str, data: RollUpdate, expected_version: int | None
) -> Offload:
    """Assign (or unassign, with null) a roll's camera and shoot day; its clips follow."""
    offload = get_by_uuid(db, Offload, uuid)
    ensure_version(offload, expected_version)
    ensure_active(offload.project)
    changes = data.model_dump(exclude_unset=True)
    before = audit.snapshot(offload, AUDITED_FIELDS)
    if "camera_uuid" in changes:
        camera = CAMERAS.in_project(db, offload.project, changes["camera_uuid"])
        put_on_card(db, offload, camera_columns(camera))
    if "shoot_day_uuid" in changes:
        day = DAYS.in_project(db, offload.project, changes["shoot_day_uuid"])
        put_on_card(db, offload, day_columns(day))
    change = audit.diff(before, audit.snapshot(offload, AUDITED_FIELDS))
    audit.record(db, actor, "roll.update", offload, change)
    return offload
