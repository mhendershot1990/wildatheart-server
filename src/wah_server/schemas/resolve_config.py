"""Render presets: which preset Resolve renders with (dev-docs/10)."""

import datetime as dt
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.config_bodies.base import KEY, Label
from wah_server.models.config_bodies.resolve import RenderPresetFields
from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict


class _Key(Strict):
    key: str = Field(pattern=KEY)


class PresetCreate(RenderPresetFields, _Key):
    """A new preset; the key comes first in exported files."""


class PresetUpdate(Strict):
    label: Annotated[Label | None, NotNull] = None
    resolve_preset_name: Annotated[str | None, NotNull] = Field(
        default=None, min_length=1, max_length=200
    )


class PresetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    key: str
    label: str
    resolve_preset_name: str
    preset_file_name: str | None
    preset_file_sha256: str | None
    archived_at: dt.datetime | None
    version: int
