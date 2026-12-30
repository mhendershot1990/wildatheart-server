"""The path-template tokens explained for people: meaning, example, when each has a value.

Every path template may use every token. Examples are the preview's sample values.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from wah_server.models import FieldType, ProjectField
from wah_server.services import project_fields
from wah_server.services.project_variables import DATE_PARTS
from wah_server.templates import SAMPLE_VALUES

SAMPLE_DATE = date(2026, 1, 31)
SAMPLE_TEXT = "Sample"


@dataclass(frozen=True)
class Token:
    name: str
    meaning: str
    example: str


@dataclass(frozen=True)
class TokenGroup:
    title: str
    has_value: str  # when these tokens have a value
    tokens: list[Token]


# (name, meaning) per group; the order is the order on the page.
_PROJECT = [
    ("project_code", "The project's code, as typed when it was created."),
    ("title", "The project's name."),
    (
        "year",
        "The year the project was created in wah-server. It never changes; for a shoot or "
        "publish year use a date field's .year.",
    ),
    (
        "project_path",
        "The project's whole folder path, several folders deep. Start a folder with it to stay "
        "in the project, or use it on another location to mirror the project there.",
    ),
]
_SHOOT = [
    ("session", "The shoot day's label (e.g. INTERVIEW); without one, its number as 01, 02 …"),
    ("day", "The shoot day's number: 1, 2, 3 … Write {day:02} for 01, 02."),
    ("day_date", "The shoot day's date, if one was entered (YYYY-MM-DD)."),
    ("unit", "The shoot day's unit, e.g. Main or 2nd Unit (Main unless set)."),
    ("camera", "The camera label on the roll, e.g. A."),
    ("roll", "The card or roll name, e.g. A001."),
    ("lang", "The language set on the files or sent by the tool, e.g. for subtitles."),
]
_TOOL = [
    ("clip", "The clip's name."),
    ("timeline", "The Resolve timeline's name."),
    ("preset", "The render preset's code."),
    ("ext", "The file extension, without the dot."),
]
_SERVER = [
    ("date", "The day the path is made (UTC). Not the shoot date: see {day_date}."),
    ("user", "The username of whoever starts the copy or render."),
    ("asset_type", "The code of the file's asset type."),
    (
        "version",
        "The next free version number in that folder: 1, 2, 3 … Write {version:03} for 001. "
        "File names only.",
    ),
]


def token_groups(db: Session) -> list[TokenGroup]:
    """Every token a template may use, grouped by where its value comes from."""
    return [
        TokenGroup(
            "From the project",
            "Always, except {project_path} while a new project's folder is being named.",
            _built(_PROJECT),
        ),
        TokenGroup(
            "From project fields",
            "When the project has that field filled in. Dotted parts give a choice's label or "
            "attributes and a date's year, month or day.",
            _field_tokens(db),
        ),
        TokenGroup(
            "From the shoot day and card",
            "When files are copied or rendered for a shoot day; camera and roll when known.",
            _built(_SHOOT),
        ),
        TokenGroup("From Resolve and other tools", "When a tool sends it.", _built(_TOOL)),
        TokenGroup(
            "Filled in by the server",
            "When files are copied or rendered. A new project's folder only has {date}.",
            _built(_SERVER),
        ),
    ]


def tool_tokens() -> frozenset[str]:
    """The tokens only a tool sends: copied files never have them."""
    return frozenset(name for name, _ in _TOOL)


def field_samples(db: Session) -> dict[str, Any]:
    """Example values for every project field token (archived fields too)."""
    values: dict[str, Any] = {}
    for field in project_fields.list_fields(db, include_archived=True):
        values.update(_field_sample(field))
    return values


def _built(entries: list[tuple[str, str]]) -> list[Token]:
    return [Token(name, meaning, str(SAMPLE_VALUES[name])) for name, meaning in entries]


def _field_tokens(db: Session) -> list[Token]:
    tokens: list[Token] = []
    for field in project_fields.list_fields(db):
        for name, example in _field_sample(field).items():
            meaning = _field_meaning(field, name)
            tokens.append(Token(name, meaning, str(example)))
    return tokens


def _field_meaning(field: ProjectField, name: str) -> str:
    if name == field.key:
        return f"{field.label} ({field.field_type.value} field)."
    part = name.split(".", 1)[1]
    if part == "label":
        return f"The label of the chosen {field.label}."
    if part in DATE_PARTS and field.field_type is FieldType.DATE:
        return f"The {part} of {field.label}."
    if part == field.group_key:
        return f"The {field.group_label or part} code of the chosen {field.label}."
    return f"The “{part}” attribute of the chosen {field.label}."


def _field_sample(field: ProjectField) -> dict[str, Any]:
    key = field.key
    if field.field_type is FieldType.DATE:
        parts = {"year": f"{SAMPLE_DATE.year}", "month": "01", "day": "31"}
        return {key: SAMPLE_DATE.isoformat(), **{f"{key}.{p}": v for p, v in parts.items()}}
    if field.field_type is FieldType.NUMBER:
        return {key: 1}
    if field.field_type is FieldType.CHOICE:
        return _choice_sample(field)
    return {key: SAMPLE_TEXT}


def _group(field: ProjectField) -> set[str]:
    return {field.group_key} if field.group_key else set()


def _choice_sample(field: ProjectField) -> dict[str, Any]:
    """The first option's value, label and attributes (every attribute any option has)."""
    key = field.key
    options = sorted(
        (o for o in field.options if o.archived_at is None), key=lambda o: o.sort_order
    )
    names = sorted({a for option in field.options for a in option.attributes} | _group(field))
    if not options:
        return {
            key: SAMPLE_TEXT,
            f"{key}.label": SAMPLE_TEXT,
            **dict.fromkeys((f"{key}.{a}" for a in names), SAMPLE_TEXT),
        }
    first = options[0]
    extras = first.extras
    attributes = {f"{key}.{a}": extras.get(a, SAMPLE_TEXT) for a in names}
    return {key: first.value, f"{key}.label": first.label, **attributes}
