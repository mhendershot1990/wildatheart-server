"""Body of a project field: its settings, and a choice field's options and their groups."""

import datetime as dt
import re
from typing import Annotated

from pydantic import AfterValidator, Field, model_validator

from wah_server.db.base import new_uuid
from wah_server.models.config_bodies.base import Body, Label
from wah_server.models.enums import FieldType
from wah_server.templates import BUILTIN_FIELDS

FIELD_KEY = r"^[a-z][a-z0-9_]{1,31}$"
ATTRIBUTE_KEY = r"^[a-z][a-z0-9_]{0,31}$"
# Option values end up in paths, so they are one plain segment.
OPTION_VALUE = r"^[A-Za-z0-9][A-Za-z0-9 _.+-]{0,63}$"


def _compiles(pattern: str) -> str:
    try:
        re.compile(pattern)
    except re.error as error:
        raise ValueError(f"not a valid regular expression: {error}") from error
    return pattern


def _not_builtin(key: str) -> str:
    if key in BUILTIN_FIELDS:
        raise ValueError(f"'{key}' is a built-in template variable")
    return key


def _plain_attributes(attributes: dict[str, str]) -> dict[str, str]:
    if len(attributes) > 20:
        raise ValueError("at most 20 attributes")
    if "label" in attributes:
        raise ValueError("'label' is reserved: {field.label} is the option's label")
    for key, value in attributes.items():
        if value.strip() == "" or value in {".", ".."} or any(c in value for c in "/\\\x00"):
            raise ValueError(f"attribute {key} must be a plain name without separators")
    return attributes


def _group_key_free(key: str) -> str:
    if key == "label":
        raise ValueError("'label' is reserved: {field.label} is the option's label")
    return key


Pattern = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_compiles)]
FieldKey = Annotated[str, Field(pattern=FIELD_KEY), AfterValidator(_not_builtin)]
OptionValue = Annotated[str, Field(pattern=OPTION_VALUE)]
GroupKey = Annotated[str, Field(pattern=ATTRIBUTE_KEY), AfterValidator(_group_key_free)]
GroupCode = Annotated[str, Field(pattern=OPTION_VALUE)]
Attributes = Annotated[
    dict[Annotated[str, Field(pattern=ATTRIBUTE_KEY)], Annotated[str, Field(max_length=200)]],
    AfterValidator(_plain_attributes),
]
UNTIL_USED = "Editable until a project uses it."


class GroupFields(Body):
    code: GroupCode = Field(description="In paths, e.g. `01_EVENTS`. " + UNTIL_USED)
    label: Label = Field(description="Display name, e.g. `Events`.")
    sort_order: int = Field(default=0, ge=0, le=9999)


class OptionFields(Body):
    value: OptionValue = Field(description="In paths. " + UNTIL_USED)
    label: Label
    sort_order: int = Field(default=0, ge=0, le=9999)
    attributes: Attributes = Field(default_factory=dict)
    group: GroupCode | None = Field(default=None, description="The code of one of its groups.")


class _Item(Body):
    """What every option and group also has: they are edited one at a time, by uuid."""

    uuid: str = Field(default_factory=new_uuid)
    archived_at: dt.datetime | None = None
    version: int = 1


class FieldGroup(GroupFields, _Item):
    """One group of a choice field's options, e.g. the category `01_EVENTS` ("Events")."""


class FieldOption(OptionFields, _Item):
    """One choice of a `choice` field, with optional small key/value attributes."""


class ProjectFieldSettings(Body):
    label: Label
    field_type: FieldType
    required: bool = False
    pattern: Pattern | None = Field(default=None, description="Text fields only (full match).")
    sort_order: int = Field(default=0, ge=0, le=9999)
    group_key: GroupKey | None = Field(
        default=None, description="Choice fields: options are grouped, e.g. `category`."
    )
    group_label: Label | None = Field(default=None, description="e.g. `Program category`.")

    @model_validator(mode="after")
    def _fits_its_type(self) -> ProjectFieldSettings:
        if self.pattern is not None and self.field_type is not FieldType.TEXT:
            raise ValueError("only text fields can have a pattern")
        if self.group_key is not None and self.field_type is not FieldType.CHOICE:
            raise ValueError("only choice fields can group their options")
        return self


class ProjectFieldBody(ProjectFieldSettings):
    groups: list[FieldGroup] = Field(default_factory=list)
    options: list[FieldOption] = Field(default_factory=list)

    @model_validator(mode="after")
    def _items_fit(self) -> ProjectFieldBody:
        codes = [g.code for g in self.groups]
        values = [o.value for o in self.options]
        if len(set(codes)) != len(codes) or len(set(values)) != len(values):
            raise ValueError("an option value or group code appears twice")
        unknown = sorted({o.group for o in self.options if o.group} - set(codes))
        if unknown:
            raise ValueError(f"unknown option group: {', '.join(unknown)}")
        return self
