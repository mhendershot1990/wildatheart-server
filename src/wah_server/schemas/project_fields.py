"""Request/response models for admin-defined project fields and their options."""

import datetime as dt
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.config_bodies.base import Label
from wah_server.models.config_bodies.fields import (
    UNTIL_USED,
    Attributes,
    FieldKey,
    GroupCode,
    GroupFields,
    GroupKey,
    OptionFields,
    OptionValue,
    Pattern,
    ProjectFieldSettings,
)
from wah_server.models.enums import FieldType
from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict

FieldValue = Annotated[str, Field(min_length=1, max_length=500)] | int | float


class _FieldKey(Strict):
    key: FieldKey


class ProjectFieldCreate(ProjectFieldSettings, _FieldKey):
    """A new field; the key comes first in exported files."""


class ProjectFieldUpdate(Strict):
    key: Annotated[FieldKey | None, NotNull] = Field(
        default=None, description=UNTIL_USED + " Saved templates are rewritten."
    )
    label: Annotated[Label | None, NotNull] = None
    required: Annotated[bool | None, NotNull] = None
    pattern: Pattern | None = None
    sort_order: Annotated[int | None, NotNull] = Field(default=None, ge=0, le=9999)
    group_key: GroupKey | None = Field(
        default=None, description=UNTIL_USED + " Saved templates are rewritten."
    )
    group_label: Label | None = None


class GroupCreate(GroupFields):
    pass


class GroupUpdate(Strict):
    code: Annotated[GroupCode | None, NotNull] = Field(default=None, description=UNTIL_USED)
    label: Annotated[Label | None, NotNull] = None
    sort_order: Annotated[int | None, NotNull] = Field(default=None, ge=0, le=9999)


class GroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    code: str
    label: str
    sort_order: int
    projects_using: int
    archived_at: dt.datetime | None
    version: int


class OptionCreate(OptionFields):
    pass


class OptionUpdate(Strict):
    value: Annotated[OptionValue | None, NotNull] = Field(default=None, description=UNTIL_USED)
    label: Annotated[Label | None, NotNull] = None
    sort_order: Annotated[int | None, NotNull] = Field(default=None, ge=0, le=9999)
    attributes: Annotated[Attributes | None, NotNull] = None
    group: GroupCode | None = Field(default=None, description="null removes it from its group.")


class OptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    value: str
    label: str
    sort_order: int
    attributes: dict[str, Any]
    group: str | None = Field(description="Its group's code.")
    projects_using: int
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
    group_key: str | None
    group_label: str | None
    projects_using: int
    archived_at: dt.datetime | None
    version: int
    groups: list[GroupOut]
    options: list[OptionOut]
