"""A project's template variables: built-ins plus every custom field (dev-docs/02).

`{program}` is a choice field's value, `{program.label}` its label, `{program.<attr>}` each
attribute of the chosen option and `{program.<group_key>}` (e.g. `{program.category}`) the
code of its group; a date field also gives `.year`, `.month`, `.day`.
"""

from datetime import UTC, date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Principal
from wah_server.db.types import utcnow
from wah_server.models import FieldType, Project, ProjectDay, ProjectField, User
from wah_server.services.common import get_by_uuid
from wah_server.templates import BUILTIN_FIELDS, check_value

DATE_PARTS = ("year", "month", "day")
# project_path is a whole relative path on purpose (e.g. mirror the project on a cache).
MULTI_SEGMENT = frozenset({"project_path"})


def field_names(db: Session) -> frozenset[str]:
    """Every variable the custom fields provide (archived ones too: old path templates use them)."""
    names: set[str] = set()
    for field in db.scalars(select(ProjectField)):
        names.add(field.key)
        if field.field_type is FieldType.DATE:
            names.update(f"{field.key}.{part}" for part in DATE_PARTS)
        if field.field_type is FieldType.CHOICE:
            names.add(f"{field.key}.label")
            attributes = {a for option in field.options for a in option.attributes}
            if field.group_key:
                attributes.add(field.group_key)
            names.update(f"{field.key}.{a}" for a in attributes)
    return frozenset(names)


def allowed_names(db: Session) -> frozenset[str]:
    """Every variable a path template may use."""
    return BUILTIN_FIELDS | field_names(db)


def project_values(db: Session, project: Project) -> dict[str, Any]:
    """The variables a project provides, before any check (see `check_used`)."""
    created = project.created_at or utcnow()
    values: dict[str, Any] = {
        "project_code": project.code,
        "title": project.name,
        "year": created.year,
    }
    if project.root_path:
        values["project_path"] = project.root_path
    fields = {f.key: f for f in db.scalars(select(ProjectField))}
    for key, value in (project.fields or {}).items():
        values.update(_field_values(fields[key], value))
    return values


def today() -> str:
    """{date}: the day a path is made (UTC)."""
    return utcnow().astimezone(UTC).date().isoformat()


def username(db: Session, principal: Principal) -> str:
    """{user}: whoever asks for the path; an API key by its label."""
    if principal.actor.user_id is None:
        return principal.actor.label.replace(":", "_")
    return db.get_one(User, principal.actor.user_id).username


def day_values(day: ProjectDay | None) -> dict[str, Any]:
    """{day}, {day_date}, {session} and {unit} from a shoot day (session: its label, else `01`)."""
    if day is None:
        return {}
    values: dict[str, Any] = {
        "day": day.day_number,
        "session": day.session,
        "unit": day.unit,
    }
    if day.date is not None:
        values["day_date"] = day.date.isoformat()
    return values


def variables_for(db: Session, project_uuid: str) -> dict[str, Any]:
    """A project's variables by uuid (read-only preview for tools)."""
    return project_values(db, get_by_uuid(db, Project, project_uuid))


def check_used(values: dict[str, Any], used: set[str]) -> None:
    """The values a template uses must each be one plain path segment."""
    for name in sorted(used & values.keys() - MULTI_SEGMENT):
        check_value(name, values[name])


def _field_values(field: ProjectField, value: str) -> dict[str, Any]:
    key = field.key
    if field.field_type is FieldType.NUMBER:
        number = float(value)
        return {key: int(number) if number.is_integer() else number}
    if field.field_type is FieldType.DATE:
        day = date.fromisoformat(value)
        parts = {"year": f"{day.year}", "month": f"{day.month:02}", "day": f"{day.day:02}"}
        return {key: value, **{f"{key}.{p}": v for p, v in parts.items()}}
    if field.field_type is FieldType.CHOICE:
        option = next(o for o in field.options if o.value == value)
        attributes = {f"{key}.{a}": v for a, v in option.extras.items()}
        return {key: value, f"{key}.label": option.label, **attributes}
    return {key: value}
