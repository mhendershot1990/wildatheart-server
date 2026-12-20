"""Describing the values a copy plan is missing, so the launcher can ask for them."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import Camera, Project, ProjectField, ShootDay
from wah_server.schemas.copy_preview import MissingVariable, Source, VariableOption
from wah_server.services.project_variables import DATE_PARTS

LABELS: dict[str, tuple[Source, str]] = {
    "roll": ("roll", "Roll name"),
    "camera": ("camera", "Camera"),
    "day": ("shoot_day", "Shoot day"),
    "session": ("shoot_day", "Shoot day / session"),
    "day_date": ("shoot_day", "Shoot day with a date"),
    "unit": ("shoot_day", "Shoot day unit"),
}


def describe_missing(
    db: Session, project: Project, missing: dict[str, set[str]]
) -> list[MissingVariable]:
    """One entry per missing variable: label, where it comes from and the choices if known."""
    fields = {f.key: f for f in db.scalars(select(ProjectField))}
    return [_describe(db, project, name, fields, sorted(missing[name])) for name in sorted(missing)]


def refuse_missing(db: Session, project: Project, missing: dict[str, set[str]]) -> None:
    """422 `missing_variables` listing every value the plan still needs."""
    if not missing:
        return
    described = describe_missing(db, project, missing)
    names = [m.name for m in described]
    raise AppError(
        422,
        "missing_variables",
        f"The copy plan needs: {', '.join(m.label for m in described)}.",
        {
            "missing": names,
            "profiles": sorted({p for m in described for p in m.profiles}),
            "variables": [m.model_dump() for m in described],
        },
    )


def _describe(
    db: Session,
    project: Project,
    name: str,
    fields: dict[str, ProjectField],
    profiles: list[str],
) -> MissingVariable:
    key = name.split(".", maxsplit=1)[0]
    if name in LABELS:
        source, label = LABELS[name]
        options = _record_options(db, project, name)
        return MissingVariable(
            name=name, label=label, source=source, options=options, profiles=profiles
        )
    if key in fields:
        return _field_variable(name, fields[key], profiles)
    return MissingVariable(name=name, label=name, source="other", profiles=profiles)


def _record_options(db: Session, project: Project, name: str) -> list[VariableOption] | None:
    if name == "roll":
        return None
    if name == "camera":
        cameras = db.scalars(
            select(Camera).where(Camera.project_id == project.id).order_by(Camera.label)
        )
        return [VariableOption(value=c.uuid, label=c.label) for c in cameras]
    days = db.scalars(
        select(ShootDay)
        .where(ShootDay.project_id == project.id)
        .order_by(ShootDay.day_number, ShootDay.unit)
    )
    usable = [d for d in days if name != "day_date" or d.date is not None]
    return [VariableOption(value=d.uuid, label=_day_label(d)) for d in usable]


def _day_label(day: ShootDay) -> str:
    label = day.label or f"Day {day.day_number}"
    return f"{label} ({day.date.isoformat()})" if day.date else label


def _field_variable(name: str, field: ProjectField, profiles: list[str]) -> MissingVariable:
    """A project field (or one of its extras, `program.category`): set it on the project."""
    part = name.partition(".")[2]
    label = f"{field.label} ({part})" if part else field.label
    options = None
    if field.options:
        wanted = part if part and part != "label" and part not in DATE_PARTS else None
        options = [
            VariableOption(value=o.value, label=o.label)
            for o in field.options
            if o.archived_at is None and (wanted is None or wanted in o.attributes)
        ]
    return MissingVariable(
        name=name,
        label=label,
        source="project_field",
        field=field.key,
        options=options,
        profiles=profiles,
    )
