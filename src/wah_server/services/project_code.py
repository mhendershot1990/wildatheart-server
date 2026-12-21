"""Suggesting a new project's code from the `project_code_template` setting (dev-docs/03).

The template uses the path-template engine (templates.py) with a smaller vocabulary: project
fields (`{program}`, `{program.category}`, `{publish_date.year}`), `{year}` (this year) and
`{seq}` (`{seq:03}` → 001), the next number among existing codes with the same text around
it. Archived projects count, so a code is never reused. It is only a suggestion: the code
stays editable and is checked like any typed one.
"""

import re
from dataclasses import dataclass
from string import Formatter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.auth.principal import Actor
from wah_server.db.types import utcnow
from wah_server.errors import AppError
from wah_server.models import Project
from wah_server.paths import UnsafePathError
from wah_server.schemas.projects import PROJECT_CODE
from wah_server.services.app_settings import (
    PROJECT_CODE_TEMPLATE,
    get_row,
    get_setting,
    set_setting,
)
from wah_server.services.path_tokens import field_samples
from wah_server.services.project_variables import field_names
from wah_server.templates import check_known, fill, template_fields

SEQ = "seq"
CODE = re.compile(PROJECT_CODE)
_MARK = "\x00"


class _Mark:
    """Stands in for {seq} to find the text before and after the number."""

    def __format__(self, spec: str) -> str:
        return _MARK


def code_template(db: Session) -> str | None:
    """The template, or None while codes are typed freely."""
    return get_setting(db, PROJECT_CODE_TEMPLATE)


@dataclass(frozen=True)
class CodeTemplate:
    template: str | None
    sample: str | None  # filled with sample values; None if unset or it no longer fills
    version: int  # 0 until first saved


def describe_template(db: Session) -> CodeTemplate:
    """The saved template, a sample code from it, and its version for If-Match."""
    row = get_row(db, PROJECT_CODE_TEMPLATE)
    if row is None or not row.value:
        return CodeTemplate(None, None, 0 if row is None else row.version)
    try:
        sample = sample_code(db, row.value)
    except UnsafePathError:
        sample = None
    return CodeTemplate(row.value, sample, row.version)


def code_tokens(db: Session) -> frozenset[str]:
    """The tokens a code template may use."""
    return field_names(db) | {"year", SEQ}


def sample_code(db: Session, template: str) -> str:
    """The template filled with sample field values, this year and {seq} = 1."""
    values: dict[str, Any] = {**field_samples(db), "year": utcnow().year, SEQ: 1}
    return fill(template, values)


def validate_code_template(db: Session, template: str) -> str:
    """Known tokens, {seq} once, and a sample result that is a valid code; 422 otherwise."""
    try:
        check_known(template, code_tokens(db))
        _check_seq(template)
        sample = sample_code(db, template)
    except UnsafePathError as error:
        raise AppError(422, "invalid_template", f"Project code template: {error}") from error
    if not CODE.match(sample):
        raise AppError(
            422,
            "invalid_template",
            f"Project code template gives '{sample}': a code is up to 32 letters, digits, "
            "- and _, starting with a letter or digit.",
        )
    return template


def set_code_template(
    db: Session, actor: Actor, template: str | None, expected_version: int | None
) -> CodeTemplate:
    """Save the template (checked first); None or blank goes back to free-typed codes."""
    cleaned = (template or "").strip() or None
    if cleaned is not None:
        validate_code_template(db, cleaned)
    set_setting(db, actor, PROJECT_CODE_TEMPLATE, cleaned, expected_version)
    return describe_template(db)


def suggest_code(db: Session, values: dict[str, Any]) -> str | None:
    """The next code for a project with these variables; None without a template or values."""
    template = code_template(db)
    if not template:
        return None
    values = {"year": utcnow().year, **values}
    if any(values.get(name) in (None, "") for name in template_fields(template) - {SEQ}):
        return None
    try:
        prefix, suffix = fill(template, {**values, SEQ: _Mark()}).split(_MARK)
        code = fill(template, {**values, SEQ: _next_number(db, prefix, suffix)})
    except UnsafePathError, ValueError:
        return None  # e.g. a template saved before a field it uses changed type
    return code if CODE.match(code) else None


def _check_seq(template: str) -> None:
    specs = [spec for _, name, spec, _ in Formatter().parse(template) if name == SEQ]
    if len(specs) != 1:
        raise UnsafePathError("use {seq} exactly once: it keeps each code unique")
    try:
        digits = format(10, specs[0] or "")
    except ValueError as error:
        raise UnsafePathError(f"{{seq:{specs[0]}}} isn't a number format") from error
    if not digits.isdigit():
        raise UnsafePathError(f"{{seq:{specs[0]}}} must give only digits, like {{seq:03}}")


def _next_number(db: Session, prefix: str, suffix: str) -> int:
    pattern = re.compile(re.escape(prefix) + r"(\d+)" + re.escape(suffix))
    stmt = select(Project.code).where(Project.code.startswith(prefix, autoescape=True))
    numbers = [int(m.group(1)) for code in db.scalars(stmt) if (m := pattern.fullmatch(code))]
    return max(numbers, default=0) + 1
