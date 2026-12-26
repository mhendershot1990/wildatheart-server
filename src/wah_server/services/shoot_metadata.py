"""Shoot days and cameras of a project (dev-docs/02 Projects)."""

from typing import Any

from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.errors import AppError
from wah_server.models import Camera, Project, ProjectDay
from wah_server.models.shoot import PickListEntry
from wah_server.schemas.projects import (
    CameraCreate,
    CameraOut,
    CameraUpdate,
    ShootDayCreate,
    ShootDayOut,
    ShootDayUpdate,
)
from wah_server.services import audit
from wah_server.services.common import PageRequest, ensure_version, get_by_uuid
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.project_guard import ensure_active
from wah_server.services.shoot_columns import camera_edited, day_edited

NOT_AUDITED = {"uuid", "version"}


def list_shoot_days(
    db: Session, project_uuid: str, page: PageRequest
) -> tuple[list[ShootDayOut], str | None]:
    """A project's shoot days, newest first."""
    project = get_by_uuid(db, Project, project_uuid)
    rows, next_cursor = DAYS.page(project, page)
    return [_day_out(project, d) for d in rows], next_cursor


def create_shoot_day(
    db: Session, actor: Actor, project_uuid: str, data: ShootDayCreate
) -> ShootDayOut:
    """Add a shoot day; (day_number, unit) must be new in the project."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    _ensure_day_free(project, data.day_number, data.unit)
    day = ProjectDay(**data.model_dump())
    DAYS.save(db, project, day)
    out = _day_out(project, day)
    _record(db, actor, "shoot_day.create", audit.Change(after=_audited(out)), day)
    return out


def update_shoot_day(
    db: Session, actor: Actor, uuid: str, data: ShootDayUpdate, expected_version: int | None
) -> ShootDayOut:
    """Edit a shoot day of an active project; its cards and clips follow."""
    project, day = DAYS.find(db, uuid)
    ensure_version(day, expected_version)
    ensure_active(project)
    edited = _edited(day, data.model_dump(exclude_unset=True))
    if (edited.day_number, edited.unit) != (day.day_number, day.unit):
        _ensure_day_free(project, edited.day_number, edited.unit)
    DAYS.save(db, project, edited)
    day_edited(db, project.id, day, edited)
    out = _day_out(project, edited)
    change = audit.diff(_audited(_day_out(project, day)), _audited(out))
    _record(db, actor, "shoot_day.update", change, day)
    return out


def list_cameras(
    db: Session, project_uuid: str, page: PageRequest
) -> tuple[list[CameraOut], str | None]:
    """A project's cameras, newest first."""
    project = get_by_uuid(db, Project, project_uuid)
    rows, next_cursor = CAMERAS.page(project, page)
    return [_camera_out(project, c) for c in rows], next_cursor


def create_camera(db: Session, actor: Actor, project_uuid: str, data: CameraCreate) -> CameraOut:
    """Add a camera; its label must be new in the project."""
    project = get_by_uuid(db, Project, project_uuid)
    ensure_active(project)
    _ensure_label_free(project, data.label)
    camera = Camera(**data.model_dump())
    CAMERAS.save(db, project, camera)
    out = _camera_out(project, camera)
    _record(db, actor, "camera.create", audit.Change(after=_audited(out)), camera)
    return out


def update_camera(
    db: Session, actor: Actor, uuid: str, data: CameraUpdate, expected_version: int | None
) -> CameraOut:
    """Edit a camera of an active project; its cards and clips follow."""
    project, camera = CAMERAS.find(db, uuid)
    ensure_version(camera, expected_version)
    ensure_active(project)
    edited = _edited(camera, data.model_dump(exclude_unset=True))
    if edited.label != camera.label:
        _ensure_label_free(project, edited.label)
    CAMERAS.save(db, project, edited)
    camera_edited(db, project.id, camera, edited)
    out = _camera_out(project, edited)
    change = audit.diff(_audited(_camera_out(project, camera)), _audited(out))
    _record(db, actor, "camera.update", change, camera)
    return out


def _edited[E: PickListEntry](entry: E, changes: dict[str, Any]) -> E:
    return entry.model_copy(update={**changes, "version": entry.version + 1})


def _day_out(project: Project, day: ProjectDay) -> ShootDayOut:
    return ShootDayOut(project_uuid=project.uuid, **day.model_dump())


def _camera_out(project: Project, camera: Camera) -> CameraOut:
    return CameraOut(project_uuid=project.uuid, **camera.model_dump())


def _audited(out: ShootDayOut | CameraOut) -> dict[str, Any]:
    return out.model_dump(mode="json", exclude=NOT_AUDITED)


def _record(
    db: Session, actor: Actor, action: str, change: audit.Change, entry: PickListEntry
) -> None:
    kind = "project_day" if isinstance(entry, ProjectDay) else "camera"
    audit.record(db, actor, action, audit.EntityRef(kind, entry.uuid), change)


def _ensure_day_free(project: Project, day_number: int, unit: str) -> None:
    if project.find_day(day_number, unit) is not None:
        raise AppError(
            409,
            "shoot_day_exists",
            f"Day {day_number} ({unit}) already exists in this project.",
            {"day_number": day_number, "unit": unit},
        )


def _ensure_label_free(project: Project, label: str) -> None:
    if project.find_camera(label) is not None:
        raise AppError(
            409,
            "camera_label_taken",
            f"Camera {label} already exists in this project.",
            {"label": label},
        )
