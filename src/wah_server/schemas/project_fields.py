"""Request/response models for admin-defined project fields and their options."""

import datetime as dt
import re
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from wah_server.models.enums import FieldType
from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict
from wah_server.templates import BUILTIN_FIELDS

FIELD_KEY = r"^[a-z][a-z0-9_]{1,31}$"
ATTRIBUTE_KEY = r"^[a-z][a-z0-9_]{0,31}$"
# Option values end up in paths, so they are one plain segment.
OPTION_VALUE = r"^[A-Za-z0-9][A-Za-z0-9 _.+-]{0,63}$"
Label = Annotated[str, Field(min_length=1, max_length=100)]
FieldValue = Annotated[str, Field(min_length=1, max_length=500)] | int | float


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


Pattern = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_compiles)]
Attributes = Annotated[
    dict[Annotated[str, Field(pattern=ATTRIBUTE_KEY)], Annotated[str, Field(max_length=200)]],
    AfterValidator(_plain_attributes),
]


class ProjectFieldCreate(Strict):
    key: Annotated[str, Field(pattern=FIELD_KEY), AfterValidator(_not_builtin)]
    label: Label
    field_type: FieldType
    required: bool = False
    pattern: Pattern | None = Field(default=None, description="Text fields only (full match).")
    sort_order: int = Field(default=0, ge=0, le=9999)

    @model_validator(mode="after")
    def _pattern_is_for_text(self) -> ProjectFieldCreate:
        if self.pattern is not None and self.field_type is not FieldType.TEXT:
            raise ValueError("only text fields can have a pattern")
        return self


class ProjectFieldUpdate(Strict):
    label: Annotated[Label | None, NotNull] = None
    required: Annotated[bool | None, NotNull] = None
    pattern: Pattern | None = None
    sort_order: Annotated[int | None, NotNull] = Field(default=None, ge=0, le=9999)


class OptionCreate(Strict):
    value: str = Field(pattern=OPTION_VALUE)
    label: Label
    sort_order: int = Field(default=0, ge=0, le=9999)
    attributes: Attributes = Field(default_factory=dict)


class OptionUpdate(Strict):
    label: Annotated[Label | None, NotNull] = None
    sort_order: Annotated[int | None, NotNull] = Field(default=None, ge=0, le=9999)
    attributes: Annotated[Attributes | None, NotNull] = None


class OptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    value: str
    label: str
    sort_order: int
    attributes: dict[str, Any]
    archived_at: dt.datetime | None
    version: int


class ProjectFieldOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    key: str
    label: str
    field_type: FieldType
    required: bool
    pattern: str | None
    sort_order: int
    archived_at: dt.datetime | None
    version: int
    options: list[OptionOut]
