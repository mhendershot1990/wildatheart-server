"""The path-template tokens explained for people: meaning, example, where each one works.

Where a token works comes from the same sets the checks use (`templates.py`), so the help
can't drift from what the server accepts. Examples are the preview's sample values.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from wah_server.models import FieldType, ProjectField
from wah_server.services import project_fields
from wah_server.services.project_variables import DATE_PARTS
from wah_server.templates import OFFLOAD_FIELDS, ROOT_FIELDS, SAMPLE_VALUES

SAMPLE_DATE = date(2026, 1, 31)
SAMPLE_TEXT = "Sample"


@dataclass(frozen=True)
class Token:
    name: str
    meaning: str
    example: str
    in_project_folder: bool  # usable in the project_root profile (naming a new project)
    in_offloads: bool  # known when the launcher copies a card
    in_tools: bool = True  # Resolve plugin, worker and scripts: always


@dataclass(frozen=True)
class TokenGroup:
    title: str
    intro: str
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
        "The project's whole folder path, several folders deep. Use it to mirror the "
        "project's folders on another drive, e.g. proxies on LucidLink.",
    ),
]
_SHOOT = [
    ("session", "The shoot day's label (e.g. INTERVIEW); without one, its number as 01, 02 …"),
    ("day", "The shoot day's number: 1, 2, 3 … Write {day:02} for 01, 02."),
    ("day_date", "The shoot day's date, if one was entered (YYYY-MM-DD)."),
    ("unit", "The shoot day's unit, e.g. Main or 2nd Unit (Main unless set)."),
    ("camera", "The camera label on the roll, e.g. A."),
    ("roll", "The card or roll name, e.g. A001."),
]
_TOOL = [
    ("clip", "The clip's name."),
    ("timeline", "The Resolve timeline's name."),
    ("preset", "The render preset's key."),
    ("lang", "A language code, for subtitles."),
    ("ext", "The file extension, without the dot."),
]
_SERVER = [
    ("date", "Today's date (UTC) when the path is made. Not the shoot date: see {day_date}."),
    ("user", "The username of whoever asks for the path."),
    ("asset_type", "This profile's asset type key."),
    (
        "version",
        "The next free version number in that folder: 1, 2, 3 …, padded to "
        "“Version digits”. File names only.",
    ),
]


def token_groups(db: Session) -> list[TokenGroup]:
    """Every token a template may use, grouped by where its value comes from."""
    return [
        TokenGroup("From the project", "Filled in from the project record.", _built(_PROJECT)),
        TokenGroup(
            "From project fields",
            "One per project field (Project fields page); dotted parts give a choice's "
            "label or attributes and a date's year, month or day.",
            _field_tokens(db),
        ),
        TokenGroup(
            "From the shoot day and card",
            "Known when a card is copied (from its roll and shoot day), or sent by the tool.",
            _built(_SHOOT),
        ),
        TokenGroup("From Resolve and other tools", "Sent by the tool asking.", _built(_TOOL)),
        TokenGroup("Filled in by the server", "Set when the path is made.", _built(_SERVER)),
    ]


def field_samples(db: Session) -> dict[str, Any]:
    """Example values for every project field token (archived fields too)."""
    values: dict[str, Any] = {}
    for field in project_fields.list_fields(db, include_archived=True):
        values.update(_field_sample(field))
    return values


def _built(entries: list[tuple[str, str]]) -> list[Token]:
    return [
        Token(
            name=name,
            meaning=meaning,
            example=_example(name),
            in_project_folder=name in ROOT_FIELDS,
            in_offloads=name in OFFLOAD_FIELDS,
        )
        for name, meaning in entries
    ]


def _example(name: str) -> str:
    if name == "version":
        return "001"
    return str(SAMPLE_VALUES.get(name, ""))


def _field_tokens(db: Session) -> list[Token]:
    tokens: list[Token] = []
    for field in project_fields.list_fields(db):
        for name, example in _field_sample(field).items():
            meaning = _field_meaning(field, name)
            tokens.append(Token(name, meaning, str(example), True, True))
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
