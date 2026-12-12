"""Rolls (camera cards): listing, camera/day assignment, and creation for the offload flow.

A roll's status is derived from its offloads and is never edited here (dev-docs/03).
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import Camera, Project, Roll, RollStatus, ShootDay
from wah_server.schemas.rolls import RollCreate, RollUpdate
from wah_server.services import audit
from wah_server.services.common import PageRequest, ensure_version, get_by_uuid, paginate
from wah_server.services.project_guard import ensure_active

AUDITED_FIELDS = [
    "project_uuid",
    "name",
    "card_format",
    "status",
    "camera_uuid",
    "shoot_day_uuid",
    "volume_name",
    "volume_uuid",
    "media_serial",
    "capacity_bytes",
]


@dataclass(frozen=True)
class RollFilters:
    status: RollStatus | None = None
    shoot_day_uuid: str | None = None
    camera_uuid: str | None = None


def list_rolls(
    db: Session, project_uuid: str, filters: RollFilters, page: PageRequest
) -> tuple[list[Roll], str | None]:
    """A project's rolls, newest first, optionally filtered by status, shoot day or camera."""
    project = get_by_uuid(db, Project, project_uuid)
    stmt = select(Roll).where(Roll.project_id == project.id)
    if filters.status is not None:
        stmt = stmt.where(Roll.status == filters.status)
    if filters.shoot_day_uuid is not None:
        stmt = stmt.where(Roll.shoot_day.has(ShootDay.uuid == filters.shoot_day_uuid))
    if filters.camera_uuid is not None:
        stmt = stmt.where(Roll.camera.has(Camera.uuid == filters.camera_uuid))
    return paginate(db, stmt, Roll, page)


def get_roll(db: Session, uuid: str) -> Roll:
    """One roll by uuid."""
    return get_by_uuid(db, Roll, uuid)


def create_roll(db: Session, actor: Actor, project_uuid: str, data: RollCreate) -> Roll:
    """Register a new roll in an active project. Called by offload registration, not a router."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    if db.scalar(select(Roll.id).where(Roll.project_id == project.id, Roll.name == data.name)):
        raise AppError(409, "roll_name_taken", f"Roll {data.name} already exists in this project.")
    roll = Roll(
        project=project,
        camera=camera_in_project(db, project, data.camera_uuid),
        shoot_day=shoot_day_in_project(db, project, data.shoot_day_uuid),
        **data.model_dump(exclude={"camera_uuid", "shoot_day_uuid"}),
    )
    db.add(roll)
    db.flush()
    after = audit.snapshot(roll, AUDITED_FIELDS)
    audit.record(db, actor, "roll.create", roll, audit.Change(after=after))
    return roll


def update_roll(
    db: Session, actor: Actor, uuid: str, data: RollUpdate, expected_version: int | None
) -> Roll:
    """Assign (or unassign, with null) a roll's camera and shoot day."""
    roll = get_by_uuid(db, Roll, uuid)
    ensure_version(roll, expected_version)
    ensure_active(roll.project)
    changes = data.model_dump(exclude_unset=True)
    before = audit.snapshot(roll, AUDITED_FIELDS)
    if "camera_uuid" in changes:
        roll.camera = camera_in_project(db, roll.project, changes["camera_uuid"])
    if "shoot_day_uuid" in changes:
        roll.shoot_day = shoot_day_in_project(db, roll.project, changes["shoot_day_uuid"])
    db.flush()
    change = audit.diff(before, audit.snapshot(roll, AUDITED_FIELDS))
    audit.record(db, actor, "roll.update", roll, change)
    return roll


def camera_in_project(db: Session, project: Project, uuid: str | None) -> Camera | None:
    """The camera by uuid (None for None); 422 `wrong_project` if it's another project's."""
    if uuid is None:
        return None
    camera = get_by_uuid(db, Camera, uuid)
    _ensure_same_project(project, camera.project_id, "camera")
    return camera


def shoot_day_in_project(db: Session, project: Project, uuid: str | None) -> ShootDay | None:
    """The shoot day by uuid (None for None); 422 `wrong_project` if it's another project's."""
    if uuid is None:
        return None
    day = get_by_uuid(db, ShootDay, uuid)
    _ensure_same_project(project, day.project_id, "shoot day")
    return day


def _ensure_same_project(project: Project, other_project_id: int, what: str) -> None:
    if other_project_id != project.id:
        raise AppError(422, "wrong_project", f"That {what} belongs to another project.")
