"""Describing the values a copy plan is missing, so the launcher can ask for them."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import Project, ProjectDay, ProjectField
from wah_server.schemas.copy_preview import FolderNeeded, MissingVariable, Source, VariableOption
from wah_server.services.copy_plan import Plan
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_folders import Missing
from wah_server.services.plan_summary import untagged_paths
from wah_server.services.project_variables import DATE_PARTS

LABELS: dict[str, tuple[Source, str]] = {
    "roll": ("roll", "Roll name"),
    "camera": ("camera", "Camera"),
    "lang": ("lang", "Language"),
    "day": ("shoot_day", "Shoot day"),
    "session": ("shoot_day", "Shoot day / session"),
    "day_date": ("shoot_day", "Shoot day with a date"),
    "unit": ("shoot_day", "Shoot day unit"),
}


def describe_missing(
    db: Session, project: Project, missing: dict[str, Missing]
) -> list[MissingVariable]:
    """One entry per missing variable: label, where it comes from and the choices if known."""
    fields = {f.key: f for f in db.scalars(select(ProjectField))}
    return [_describe(project, name, fields, missing[name]) for name in sorted(missing)]


def describe_choices(plan: Plan) -> list[FolderNeeded]:
    """The asset types whose folder the user has to choose."""
    return [
        FolderNeeded(
            asset_type=key, path_templates=choice.path_templates, paths=sorted(choice.paths)
        )
        for key, choice in sorted(plan.folder_choices.items())
    ]


def refuse_incomplete(db: Session, project: Project, plan: Plan) -> None:
    """422 until every file has a type, every type a folder and every folder its values."""
    untagged = untagged_paths(plan)
    if untagged:
        raise AppError(
            422,
            "untagged_files",
            "Some files have no asset tag. Tag them or skip them.",
            {"paths": untagged[:50], "count": len(untagged)},
        )
    needed = describe_choices(plan)
    if needed:
        raise AppError(
            422,
            "folder_needed",
            f"Choose a folder for: {', '.join(n.asset_type for n in needed)}.",
            {"folders_needed": [n.model_dump() for n in needed]},
        )
    _refuse_missing(db, project, plan.missing)


def _refuse_missing(db: Session, project: Project, missing: dict[str, Missing]) -> None:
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
            "path_templates": sorted({p for m in described for p in m.path_templates}),
            "variables": [m.model_dump() for m in described],
        },
    )


def _describe(
    project: Project,
    name: str,
    fields: dict[str, ProjectField],
    missing: Missing,
) -> MissingVariable:
    key = name.split(".", maxsplit=1)[0]
    path_templates, paths = sorted(missing.path_templates), sorted(missing.paths)
    if name in LABELS:
        source, label = LABELS[name]
        options = _record_options(project, name)
        return MissingVariable(
            name=name,
            label=label,
            source=source,
            options=options,
            path_templates=path_templates,
            paths=paths,
        )
    if key in fields:
        return _field_variable(name, fields[key], missing)
    return MissingVariable(
        name=name, label=name, source="other", path_templates=path_templates, paths=paths
    )


def _record_options(project: Project, name: str) -> list[VariableOption] | None:
    if name in {"roll", "lang"}:
        return None
    if name == "camera":
        cameras = sorted(CAMERAS.entries(project), key=lambda c: c.label)
        return [VariableOption(value=c.uuid, label=c.label) for c in cameras]
    days = sorted(DAYS.entries(project), key=lambda d: (d.day_number, d.unit))
    usable = [d for d in days if name != "day_date" or d.date is not None]
    return [VariableOption(value=d.uuid, label=_day_label(d)) for d in usable]


def _day_label(day: ProjectDay) -> str:
    label = day.label or f"Day {day.day_number}"
    return f"{label} ({day.date.isoformat()})" if day.date else label


def _field_variable(name: str, field: ProjectField, missing: Missing) -> MissingVariable:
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
        path_templates=sorted(missing.path_templates),
        paths=sorted(missing.paths),
    )
