"""Describing the values a copy plan is missing, so the launcher can ask for them."""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import PlanState, Project, ProjectDay, ProjectField
from wah_server.schemas.copy_preview import MissingVariable, Source, Unplaced, VariableOption
from wah_server.services.pick_lists import CAMERAS, DAYS
from wah_server.services.plan_folders import Missing
from wah_server.services.plan_model import Plan
from wah_server.services.plan_summary import clash_summary, untagged_paths, whole_folders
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


def describe_unplaced(plan: Plan) -> list[Unplaced]:
    """The tagged files that still need a path."""
    planned = [f for f in plan.files() if f.decision.state is PlanState.PLANNED]
    by_type: dict[str, list[str]] = defaultdict(list)
    for file in planned:
        if file.decision.asset_type and not all(take.places for take in file.decision.takes):
            by_type[file.decision.asset_type.key].append(file.path)
    everything = [f.path for f in planned]
    return [
        Unplaced(asset_type=key, paths=whole_folders(by_type[key], everything))
        for key in sorted(by_type)
    ]


def refuse_incomplete(db: Session, project: Project, plan: Plan) -> None:
    """422 until every file a job takes has one job, a type and a path, and each path its values."""
    clashes = clash_summary(plan)
    if clashes:
        raise AppError(
            422,
            "workflow_clash",
            "Several workflows want the same files. Pick one for them, or several that copy them "
            "to different places, or change the filters.",
            {"clashes": [clash.model_dump() for clash in clashes]},
        )
    untagged = untagged_paths(plan)
    if untagged:
        raise AppError(
            422,
            "untagged_files",
            "Some files have no asset type. Give them one or skip them.",
            {"paths": untagged[:50], "count": len(untagged)},
        )
    unplaced = describe_unplaced(plan)
    if unplaced:
        raise AppError(
            422,
            "path_needed",
            f"Pick a path for: {', '.join(u.asset_type for u in unplaced)}. "
            "Or leave them in place, or skip them.",
            {"unplaced": [u.model_dump() for u in unplaced]},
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
    path_templates, paths = sorted(missing.path_templates), _paths(missing)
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


def _paths(missing: Missing) -> list[str]:
    return [] if missing.whole_card else sorted(missing.paths)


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
        paths=_paths(missing),
    )
