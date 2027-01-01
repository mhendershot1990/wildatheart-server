"""What schema.yml may say (dev-docs/17). schema_checks.py checks that its parts fit together."""

from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints
from pydantic import ValidationError as BadShape

from wah_server.errors import AppError
from wah_server.schemas.storage import ROOT_KEY

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
LocationKey = Annotated[str, StringConstraints(pattern=ROOT_KEY)]


Action = Literal["read", "write", "confirm_moves"]


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Location(Part):
    label: str
    has_files: bool = True


class FieldRule(Part):
    kind: Literal["text", "choice", "date", "yes_no"]
    choices: list[str] = []


class RoleRule(Part):
    can: list[Action]


class TypeRule(Part):
    label: str
    belongs_to: list[str] = []
    made_from: list[str] = []
    used_in: list[str] = []
    fields: list[str] = []
    required: list[str] = []  # must be filled in before anything is copied or added
    defaults: dict[str, str] = {}
    create: str | None = None
    unique: list[str] = []
    follows: Literal["made_from"] | None = None
    keeps_layout: bool = False  # what is in it keeps the paths it started with


class Counter(Part):
    within: list[str]
    start: int = 1


class PathRule(Part):
    when: dict[str, Any] = {}
    location: str
    folder: str | None = None
    file: str | None = None
    starter_folders: list[str] = []


def _as_list(value: object) -> object:
    return value if isinstance(value, list) else [value]


class Schema(Part):
    locations: dict[LocationKey, Location]
    fields: dict[Key, FieldRule] = {}
    roles: dict[Key, RoleRule] = {}
    types: dict[Key, TypeRule] = Field(min_length=1)
    counters: dict[Key, Counter] = {}
    paths: dict[str, Annotated[list[PathRule], BeforeValidator(_as_list)]] = {}


def parse_schema(text: str) -> Schema:
    """Read schema.yml, or raise 422 naming every mistake."""
    try:
        return Schema.model_validate(yaml.safe_load(text))
    except yaml.YAMLError as error:
        raise bad_schema([f"It isn't valid YAML: {error}"]) from error
    except BadShape as error:
        lines = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]
        raise bad_schema(lines) from error


def bad_schema(problems: list[str]) -> AppError:
    """The error that lists what is wrong with a schema."""
    message = "The schema has mistakes:\n" + "\n".join(f"  {p}" for p in problems)
    return AppError(422, "bad_schema", message, {"problems": problems})
