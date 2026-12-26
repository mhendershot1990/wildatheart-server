"""Request/response models for copy rules (dev-docs/02 config)."""

import datetime as dt
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.config_bodies import CopyRuleBody
from wah_server.models.config_bodies.paths import Glob
from wah_server.models.enums import CardFormat, FileRole, PlanAction
from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict


class _Position(Strict):
    position: int = Field(ge=0, le=9999)


class CopyRuleCreate(CopyRuleBody, _Position):
    """A new rule; the position comes first in exported files."""


class CopyRuleUpdate(Strict):
    position: Annotated[int | None, NotNull] = Field(default=None, ge=0, le=9999)
    name: Annotated[str | None, NotNull] = Field(default=None, min_length=1, max_length=100)
    match_card_format: CardFormat | None = None
    match_glob: Glob | None = None
    match_role: FileRole | None = None


class CopyRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str | None
    position: int
    name: str
    match_card_format: CardFormat | None
    match_glob: str | None
    match_role: FileRole | None
    action: PlanAction
    asset_type_key: str
    path_profile_key: str | None
    archived_at: dt.datetime | None
    version: int
