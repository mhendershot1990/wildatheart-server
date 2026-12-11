"""Request/response models for copy rules (dev-docs/02 copy_rules)."""

import datetime as dt
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wah_server.models.enums import CardFormat, FileRole, PlanAction
from wah_server.schemas.assets import ASSET_TYPE_KEY, PROFILE_KEY
from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict

Glob = Annotated[str, Field(min_length=1, max_length=300)]


class CopyRuleCreate(Strict):
    position: int = Field(ge=0, le=9999)
    name: str = Field(min_length=1, max_length=100)
    match_card_format: CardFormat | None = None
    match_glob: Glob | None = None
    match_role: FileRole | None = None
    action: PlanAction
    asset_type: str = Field(pattern=ASSET_TYPE_KEY)
    path_profile: str | None = Field(default=None, pattern=PROFILE_KEY)

    @model_validator(mode="after")
    def _copy_needs_a_profile(self) -> CopyRuleCreate:
        if self.action is PlanAction.COPY and self.path_profile is None:
            raise ValueError("a copy rule needs a path_profile")
        return self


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
