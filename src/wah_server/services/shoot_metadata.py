"""Shoot days and cameras of a project (dev-docs/02 Projects and shoot metadata)."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import Camera, Project, ShootDay
from wah_server.schemas.projects import CameraCreate, CameraUpdate, ShootDayCreate, ShootDayUpdate
from wah_server.services import audit
from wah_server.services.common import PageRequest, ensure_version, get_by_uuid, paginate
from wah_server.services.project_guard import ensure_active

SHOOT_DAY_FIELDS = ["project_uuid", "day_number", "date", "unit", "label", "notes"]
CAMERA_FIELDS = ["project_uuid", "label", "make", "model", "serial"]


def list_shoot_days(
    db: Session, project_uuid: str, page: PageRequest
) -> tuple[list[ShootDay], str | None]:
    """A project's shoot days, newest first."""
    project = get_by_uuid(db, Project, project_uuid)
    stmt = select(ShootDay).where(ShootDay.project_id == project.id)
    return paginate(db, stmt, ShootDay, page)


def create_shoot_day(
    db: Session, actor: Actor, project_uuid: str, data: ShootDayCreate
) -> ShootDay:
    """Add a shoot day; (day_number, unit) must be new in the project."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    _ensure_day_free(db, project.id, (data.day_number, data.unit))
    day = ShootDay(project=project, **data.model_dump())
    db.add(day)
    db.flush()
    after = audit.snapshot(day, SHOOT_DAY_FIELDS)
    audit.record(db, actor, "shoot_day.create", day, audit.Change(after=after))
    return day


def update_shoot_day(
    db: Session, actor: Actor, uuid: str, data: ShootDayUpdate, expected_version: int | None
) -> ShootDay:
    """Edit a shoot day of an active project."""
    day = get_by_uuid(db, ShootDay, uuid)
    ensure_version(day, expected_version)
    ensure_active(day.project)
    changes = data.model_dump(exclude_unset=True)
    key = (changes.get("day_number", day.day_number), changes.get("unit", day.unit))
    if key != (day.day_number, day.unit):
        _ensure_day_free(db, day.project_id, key)
    before = audit.snapshot(day, SHOOT_DAY_FIELDS)
    _apply(day, changes)
    db.flush()
    change = audit.diff(before, audit.snapshot(day, SHOOT_DAY_FIELDS))
    audit.record(db, actor, "shoot_day.update", day, change)
    return day


def list_cameras(
    db: Session, project_uuid: str, page: PageRequest
) -> tuple[list[Camera], str | None]:
    """A project's cameras, newest first."""
    project = get_by_uuid(db, Project, project_uuid)
    stmt = select(Camera).where(Camera.project_id == project.id)
    return paginate(db, stmt, Camera, page)


def create_camera(db: Session, actor: Actor, project_uuid: str, data: CameraCreate) -> Camera:
    """Add a camera; its label must be new in the project."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    _ensure_label_free(db, project.id, data.label)
    camera = Camera(project=project, **data.model_dump())
    db.add(camera)
    db.flush()
    after = audit.snapshot(camera, CAMERA_FIELDS)
    audit.record(db, actor, "camera.create", camera, audit.Change(after=after))
    return camera


def update_camera(
    db: Session, actor: Actor, uuid: str, data: CameraUpdate, expected_version: int | None
) -> Camera:
    """Edit a camera of an active project."""
    camera = get_by_uuid(db, Camera, uuid)
    ensure_version(camera, expected_version)
    ensure_active(camera.project)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("label", camera.label) != camera.label:
        _ensure_label_free(db, camera.project_id, changes["label"])
    before = audit.snapshot(camera, CAMERA_FIELDS)
    _apply(camera, changes)
    db.flush()
    change = audit.diff(before, audit.snapshot(camera, CAMERA_FIELDS))
    audit.record(db, actor, "camera.update", camera, change)
    return camera


def _apply(entity: ShootDay | Camera, changes: dict[str, Any]) -> None:
    for field, value in changes.items():
        setattr(entity, field, value)


def _ensure_day_free(db: Session, project_id: int, key: tuple[int, str]) -> None:
    day_number, unit = key
    existing = db.scalar(
        select(ShootDay.id).where(
            ShootDay.project_id == project_id,
            ShootDay.day_number == day_number,
            ShootDay.unit == unit,
        )
    )
    if existing is not None:
        raise AppError(
            409,
            "shoot_day_exists",
            f"Day {day_number} ({unit}) already exists in this project.",
            {"day_number": day_number, "unit": unit},
        )


def _ensure_label_free(db: Session, project_id: int, label: str) -> None:
    existing = db.scalar(
        select(Camera.id).where(Camera.project_id == project_id, Camera.label == label)
    )
    if existing is not None:
        raise AppError(
            409,
            "camera_label_taken",
            f"Camera {label} already exists in this project.",
            {"label": label},
        )
