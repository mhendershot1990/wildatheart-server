"""Render presets and job recipes: global setup for Resolve jobs (dev-docs/10)."""

import datetime as dt
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.config_bodies import JobRecipeBody
from wah_server.models.config_bodies.base import KEY, PATH_TEMPLATE_KEY, Label
from wah_server.models.config_bodies.resolve import RenderPresetFields, Steps
from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict


class _Key(Strict):
    key: str = Field(pattern=KEY)


class RecipeCreate(JobRecipeBody, _Key):
    """A new recipe; the key comes first in exported files."""


class RecipeUpdate(Strict):
    label: Annotated[Label | None, NotNull] = None
    description: str | None = Field(default=None, max_length=1000)
    steps: Annotated[Steps | None, NotNull] = None


class RecipeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    key: str
    label: str
    description: str | None
    steps: list[dict[str, Any]]
    archived_at: dt.datetime | None
    version: int


class PresetCreate(RenderPresetFields, _Key):
    """A new preset; the key comes first in exported files."""


class PresetUpdate(Strict):
    label: Annotated[Label | None, NotNull] = None
    resolve_preset_name: Annotated[str | None, NotNull] = Field(
        default=None, min_length=1, max_length=200
    )
    asset_type: Annotated[str | None, NotNull] = Field(default=None, pattern=KEY)
    path_template: Annotated[str | None, NotNull] = Field(default=None, pattern=PATH_TEMPLATE_KEY)
    link_as_proxy: Annotated[bool | None, NotNull] = None


class PresetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    key: str
    label: str
    resolve_preset_name: str
    asset_type_key: str
    path_template: str
    link_as_proxy: bool
    preset_file_name: str | None
    preset_file_sha256: str | None
    archived_at: dt.datetime | None
    version: int
