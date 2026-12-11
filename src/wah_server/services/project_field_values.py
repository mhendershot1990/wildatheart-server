"""Checking and storing a project's custom field values (dev-docs/03 Project fields).

Values are stored as canonical text: ISO dates, plain numbers, a choice's option value.
Changing a value never moves files: paths already resolved are stored on the assets.
"""

import math
import re
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import FieldType, Project, ProjectField, ProjectFieldOption
from wah_server.models.project_fields import ProjectFieldValue

FieldValue = str | int | float


def apply_values(
    db: Session, project: Project, raw: dict[str, FieldValue | None], *, creating: bool
) -> None:
    """Set (or with None, clear) field values; a new project must fill every required one."""
    fields = {f.key: f for f in db.scalars(select(ProjectField))}
    for key, value in raw.items():
        field = _settable(fields, key)
        if value is None:
            _clear(project, field)
        else:
            _store(project, field, *_canonical(field, value))
    if creating:
        _ensure_required(project, fields.values())


def _settable(fields: dict[str, ProjectField], key: str) -> ProjectField:
    field = fields.get(key)
    if field is None:
        raise AppError(422, "unknown_field", f"There is no project field '{key}'.", {"field": key})
    if field.archived_at is not None:
        raise AppError(422, "field_archived", f"The field '{key}' is archived.", {"field": key})
    return field


def _canonical(field: ProjectField, value: FieldValue) -> tuple[str, ProjectFieldOption | None]:
    """The text to store (and the option, for a choice), or 422 invalid_field_value."""
    try:
        if field.field_type is FieldType.CHOICE:
            option = _option(field, value)
            return option.value, option
        return _CONVERT[field.field_type](field, value), None
    except ValueError as error:
        raise AppError(
            422, "invalid_field_value", f"{field.label}: {error}", {"field": field.key}
        ) from error


def _text(field: ProjectField, value: FieldValue) -> str:
    if not isinstance(value, str):
        raise ValueError("expected text")
    if field.pattern is not None and re.fullmatch(field.pattern, value) is None:
        raise ValueError(f"doesn't match the pattern {field.pattern}")
    return value


def _number(_field: ProjectField, value: FieldValue) -> str:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("expected a finite number")
    return str(int(number)) if number.is_integer() else repr(number)


def _date(_field: ProjectField, value: FieldValue) -> str:
    if not isinstance(value, str):
        raise ValueError("expected a date like 2026-03-01")
    return date.fromisoformat(value).isoformat()


_CONVERT: dict[FieldType, Any] = {
    FieldType.TEXT: _text,
    FieldType.NUMBER: _number,
    FieldType.DATE: _date,
}


def _option(field: ProjectField, value: FieldValue) -> ProjectFieldOption:
    for option in field.options:
        if option.value == str(value) and option.archived_at is None:
            return option
    raise ValueError(f"'{value}' isn't one of the options")


def _store(
    project: Project, field: ProjectField, text: str, option: ProjectFieldOption | None
) -> None:
    for stored in project.field_values:
        if stored.field.key == field.key:
            stored.value, stored.option = text, option
            return
    project.field_values.append(ProjectFieldValue(field=field, value=text, option=option))


def _clear(project: Project, field: ProjectField) -> None:
    if field.required:
        raise AppError(422, "field_required", f"{field.label} is required.", {"field": field.key})
    project.field_values[:] = [v for v in project.field_values if v.field.key != field.key]


def _ensure_required(project: Project, fields: Any) -> None:
    have = {v.field.key for v in project.field_values}
    missing = sorted(f.key for f in fields if f.required and f.archived_at is None)
    missing = [key for key in missing if key not in have]
    if missing:
        raise AppError(
            422, "field_required", f"Required: {', '.join(missing)}", {"missing": missing}
        )
