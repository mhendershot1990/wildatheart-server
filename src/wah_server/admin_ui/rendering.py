"""Jinja2 templates, and turning submitted form fields into the API's request models."""

from datetime import UTC, date, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ValidationError
from starlette.datastructures import FormData

from wah_server.admin_ui.navigation import main_title
from wah_server.admin_ui.session import UiUser
from wah_server.errors import AppError

TEMPLATES = Jinja2Templates(directory=Path(__file__).parent / "templates")  # autoescapes
GAPS_SHOWN = 5


def format_when(value: datetime | None) -> str:
    if value is None:
        return "—"
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def format_day(value: date) -> str:
    return f"{value:%b} {value.day}, {value.year}"


def format_frames(frames: str) -> str:
    """`1-99,101` becomes "100 frames, 1 to 101, missing 100"."""
    spans = [[int(number) for number in span.split("-")] for span in frames.split(",")]
    count = sum(span[-1] - span[0] + 1 for span in spans)
    gaps = [(a[-1] + 1, b[0] - 1) for a, b in pairwise(spans)]
    missing = ", ".join(f"{a} to {b}" if a < b else str(a) for a, b in gaps[:GAPS_SHOWN])
    more = " and more" if len(gaps) > GAPS_SHOWN else ""
    line = f"{count:,} frames, {spans[0][0]} to {spans[-1][-1]}"
    return f"{line}, missing {missing}{more}" if gaps else line


TEMPLATES.env.filters["when"] = format_when
TEMPLATES.env.filters["frames"] = format_frames
TEMPLATES.env.filters["day"] = format_day
TEMPLATES.env.globals["main_title"] = main_title


def render(
    request: Request,
    name: str,
    me: UiUser | None,
    context: dict[str, Any] | None = None,
    status: int = 200,
) -> HTMLResponse:
    """A page. `me` (the signed-in user) drives the nav bar and the forms' CSRF token."""
    full = {"me": me, "csrf_token": me.csrf_token if me else "", **(context or {})}
    return TEMPLATES.TemplateResponse(request, name, full, status_code=status)


def text(form: FormData, name: str, *, strip: bool = True) -> str:
    value = form.get(name)
    if not isinstance(value, str):
        return ""
    return value.strip() if strip else value


def checked(form: FormData, name: str) -> bool:
    """HTML checkboxes are only sent when ticked."""
    return form.get(name) is not None


def values(form: FormData, names: list[str]) -> dict[str, str]:
    """Submitted text fields, to refill a form after an error (never passwords)."""
    return {name: text(form, name) for name in names}


def _field_name(loc: tuple[int | str, ...]) -> str:
    """The name on the page: the API's `label` is shown as the display name."""
    return ".".join("display name" if part == "label" else str(part) for part in loc)


def build[M: BaseModel](model: type[M], fields: dict[str, Any]) -> M:
    """Validate form fields with the API's own request model; 422 with readable messages."""
    try:
        return model.model_validate(fields)
    except ValidationError as exc:
        problems = [f"{_field_name(e['loc'])}: {e['msg']}" for e in exc.errors()]
        raise AppError(422, "validation_failed", "; ".join(problems)) from exc


def record_version(submitted: str) -> int:
    """The hidden `version` field of an edit form, for the optimistic lock check."""
    if not submitted.isdigit():
        raise AppError(422, "validation_failed", "Missing record version. Reload the page.")
    return int(submitted)
