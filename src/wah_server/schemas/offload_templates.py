"""Request/response models for offload templates (dev-docs/04 Offload templates)."""

import datetime as dt
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.config_bodies.base import KEY, Label
from wah_server.models.config_bodies.offload_templates import (
    Destinations,
    OffloadRule,
    OffloadTemplateBody,
    Rules,
)
from wah_server.models.enums import ExtraChecksum, OffloadLayout, VerifyMode
from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict


class _Key(Strict):
    key: str = Field(pattern=KEY)


class TemplateCreate(OffloadTemplateBody, _Key):
    """A new template; the key comes first in exported files."""


class TemplateUpdate(Strict):
    """Only the keys sent change; `rules` replaces the whole list."""

    label: Annotated[Label | None, NotNull] = None
    layout: Annotated[OffloadLayout | None, NotNull] = None
    rules: Annotated[Rules | None, NotNull] = None
    destinations: Annotated[Destinations | None, NotNull] = None
    verify_mode: Annotated[VerifyMode | None, NotNull] = None
    extra_checksums: Annotated[list[ExtraChecksum] | None, NotNull] = None


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str | None  # null: studio-wide
    key: str
    label: str
    layout: OffloadLayout
    rules: list[OffloadRule]
    destinations: list[str]
    verify_mode: VerifyMode
    extra_checksums: list[ExtraChecksum]
    archived_at: dt.datetime | None
    version: int
