"""Copying a camera's or day's facts onto cards and assets, and keeping them in step."""

from typing import Any

from sqlalchemy import ColumnElement, case, false, literal, or_, select, update
from sqlalchemy.orm import Session, aliased

from wah_server.models import Asset, Camera, Offload, ProjectDay, ResolveJob

type Columns = dict[str, Any]
CAMERA_COLUMNS = ("camera_label", "camera_make", "camera_model", "camera_serial")
DAY_COLUMNS = ("project_day", "project_date", "unit", "session")


def camera_columns(camera: Camera | None) -> Columns:
    """What a card or asset stores about its camera."""
    if camera is None:
        return dict.fromkeys(CAMERA_COLUMNS)
    values = (camera.label, camera.make, camera.model, camera.serial)
    return dict(zip(CAMERA_COLUMNS, values, strict=True))


def day_columns(day: ProjectDay | None) -> Columns:
    """What a card or asset stores about its day."""
    if day is None:
        return dict.fromkeys(DAY_COLUMNS)
    values = (day.day_number, day.date, day.unit, day.session)
    return dict(zip(DAY_COLUMNS, values, strict=True))


def shoot_columns(source: Offload | Asset) -> Columns:
    """The camera and day of a card or clip, for something made from it."""
    return {name: getattr(source, name) for name in (*CAMERA_COLUMNS, *DAY_COLUMNS)}


def shot_with(model: type[Offload | Asset], camera: Camera | None) -> ColumnElement[bool]:
    """Rows shot with this camera (none for None)."""
    return false() if camera is None else model.camera_label == camera.label


def shot_on(model: type[Offload | Asset], day: ProjectDay | None) -> ColumnElement[bool]:
    """Rows shot on this day (none for None)."""
    if day is None:
        return false()
    return (model.project_day == day.day_number) & (model.unit == day.unit)


def put_on_card(db: Session, offload: Offload, columns: Columns) -> None:
    """Set a card's camera or day; its clips, and what was made from them, follow."""
    before = {name: getattr(offload, name) for name in columns}
    for name, value in columns.items():
        setattr(offload, name, value)
    db.flush()
    clip = aliased(Asset)
    clips = select(clip.id).where(clip.offload_id == offload.id)
    of_card = or_(Asset.offload_id == offload.id, Asset.source_asset_id.in_(clips))
    _follow(db, Asset, of_card, before, columns)


def camera_edited(db: Session, project_id: int, before: Camera, after: Camera) -> None:
    """Everything shot with a camera follows an edit of it."""
    for model in (Offload, Asset):
        where = (model.project_id == project_id) & shot_with(model, before)
        _follow(db, model, where, camera_columns(before), camera_columns(after))


def day_edited(db: Session, project_id: int, before: ProjectDay, after: ProjectDay) -> None:
    """Everything shot on a day, and the day's Resolve jobs, follow an edit of it."""
    for model in (Offload, Asset):
        where = (model.project_id == project_id) & shot_on(model, before)
        _follow(db, model, where, day_columns(before), day_columns(after))
    db.execute(
        update(ResolveJob)
        .where(
            ResolveJob.project_id == project_id,
            ResolveJob.project_day == before.day_number,
            ResolveJob.unit == before.unit,
        )
        .values(project_day=after.day_number, unit=after.unit)
    )


def _follow(
    db: Session,
    model: type[Offload | Asset],
    where: ColumnElement[bool],
    before: Columns,
    after: Columns,
) -> None:
    """Change the columns that still say `before` (or nothing): a value read from the clip
    itself, or typed in by hand, stays."""
    changed = {name: value for name, value in after.items() if value != before[name]}
    if not changed:
        return
    values: Columns = {"version": model.version + 1}
    for name, value in changed.items():
        column = getattr(model, name)
        follows = or_(column.is_(None), column == before[name])
        values[name] = case((follows, literal(value, column.type)), else_=column)
    db.execute(update(model).where(where).values(values))
    db.expire_all()
