"""Body of an offload template: a saved setup for one kind of offload (dev-docs/03)."""

from typing import Annotated

from pydantic import Field, field_validator, model_validator

from wah_server.models.config_bodies.base import KEY, PATH_TEMPLATE_KEY, Body, Label
from wah_server.models.enums import (
    CardFormat,
    ExtraChecksum,
    FileRole,
    OffloadLayout,
    PlanAction,
    VerifyMode,
)

MAX_RULES = 200


class OffloadRule(Body):
    """What happens to the files it matches: everything it names must match."""

    match_glob: str | None = Field(
        default=None,
        min_length=1,
        max_length=300,
        description="Path on the source, e.g. `**/Graphics/**`. Upper and lower case are ignored.",
    )
    match_card_format: CardFormat | None = None
    match_role: FileRole | None = None
    action: PlanAction
    asset_type: str | None = Field(default=None, pattern=KEY)
    folder: str | None = Field(
        default=None,
        pattern=PATH_TEMPLATE_KEY,
        description="Path template to copy into. Default: the asset type's own.",
    )
    keep_subfolders: bool = Field(default=False, description="Used by layout sort only.")

    @field_validator("match_glob")
    @classmethod
    def _starts_on_the_source(cls, glob: str | None) -> str | None:
        if glob is not None and glob.startswith("/"):
            raise ValueError("start with a folder on the source or **, not with /")
        return glob

    @model_validator(mode="after")
    def _is_complete(self) -> OffloadRule:
        if self.match_glob is None and self.match_card_format is None and self.match_role is None:
            raise ValueError("say what to match: a path (** for everything), a format or a role")
        if self.action is PlanAction.SKIP and self.asset_type is not None:
            raise ValueError("a skip rule has no asset type")
        if self.action is not PlanAction.SKIP and self.asset_type is None:
            raise ValueError(f"a {self.action.value} rule needs an asset type")
        if self.action is not PlanAction.COPY and (self.folder or self.keep_subfolders):
            raise ValueError("only copy rules have a folder or keep subfolders")
        return self


Rules = Annotated[list[OffloadRule], Field(max_length=MAX_RULES)]
Destinations = Annotated[
    list[Label],
    Field(max_length=8, description="Labels the launcher selects at the start, e.g. NAS."),
]


class OffloadTemplateBody(Body):
    label: Label
    layout: OffloadLayout = OffloadLayout.RULES
    rules: Rules = Field(default_factory=list, description="In order; the first match wins.")
    destinations: Destinations = Field(default_factory=list)
    verify_mode: VerifyMode = VerifyMode.STANDARD
    extra_checksums: list[ExtraChecksum] = Field(
        default_factory=list, description="Made as well as xxh64."
    )
