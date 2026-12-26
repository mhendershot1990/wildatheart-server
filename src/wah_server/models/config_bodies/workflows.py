"""Body of a workflow: saved choices about which files get what tag and path (dev-docs/03)."""

from typing import Annotated, Literal

from pydantic import AfterValidator, Field, field_validator, model_validator

from wah_server.models.config_bodies.base import KEY, PATH_TEMPLATE_KEY, Body, Label
from wah_server.models.enums import (
    CardFormat,
    ExtraChecksum,
    KeepFolders,
    MatchRole,
    VerifyMode,
)

MAX_ROWS = 200


class Match(Body):
    """Which files. Every condition that is set must match."""

    asset_type: str | None = Field(default=None, pattern=KEY, description="The files' tag.")
    path: str | None = Field(
        default=None,
        min_length=1,
        max_length=300,
        description="Path on the source, e.g. `**/Graphics/**`. Upper and lower case are ignored.",
    )
    card_format: CardFormat | None = None
    role: MatchRole | None = None

    @field_validator("path")
    @classmethod
    def _starts_on_the_source(cls, path: str | None) -> str | None:
        if path is not None and path.startswith("/"):
            raise ValueError("start with a folder on the source or **, not with /")
        return path

    @model_validator(mode="after")
    def _says_something(self) -> Match:
        if not self.model_dump(exclude_none=True):
            raise ValueError("say what to match: a tag, a path (** for everything), a format …")
        return self


def _whole_clips(match: Match) -> Match:
    if match.role is MatchRole.SIDECAR or match.role is MatchRole.CARD_INDEX:
        raise ValueError(f"{match.role.value} files go with their clips; match the clips")
    return match


class AutomaticTag(Body):
    """match → tag, on every offload. Only here can sidecars and index files get their own."""

    match: Match
    asset_type: str = Field(pattern=KEY)


AutomaticTags = Annotated[
    list[AutomaticTag], Field(max_length=MAX_ROWS, description="The first match wins.")
]


class TagRow(Body):
    """match → tag, or match → skip."""

    match: Match
    asset_type: str | None = Field(default=None, pattern=KEY)
    skip: bool = False

    @model_validator(mode="after")
    def _tags_or_skips(self) -> TagRow:
        if (self.asset_type is None) != self.skip:
            raise ValueError("a tag row either gives an asset type or skips")
        if self.match.role is not MatchRole.CARD_INDEX or not self.skip:
            _whole_clips(self.match)
        return self


class CopyRow(Body):
    """match → `copy` path template, or match → leave in place."""

    match: Match
    path_template: str | None = Field(default=None, pattern=PATH_TEMPLATE_KEY)
    in_place: bool = False
    keep: KeepFolders = Field(
        default=KeepFolders.ALL,
        description="`all`: the source's folders are kept, from the folder `match.path` names "
        "(else from the top). `together`: only what must stay together.",
    )

    @model_validator(mode="after")
    def _copies_or_leaves(self) -> CopyRow:
        if (self.path_template is None) != self.in_place:
            raise ValueError("a copy row either gives a path template or leaves files in place")
        _whole_clips(self.match)
        return self


class TagStep(Body):
    type: Literal["tag"]
    rows: list[TagRow] = Field(max_length=MAX_ROWS, description="The first match wins.")


class CopyStep(Body):
    type: Literal["copy"]
    rows: list[CopyRow] = Field(max_length=MAX_ROWS, description="The first match wins.")


CopyRows = Annotated[list[CopyRow], Field(max_length=MAX_ROWS)]
Step = Annotated[TagStep | CopyStep, Field(discriminator="type")]


def _one_of_each(steps: list[Step]) -> list[Step]:
    if [step.type for step in steps] not in (["tag"], ["copy"], ["tag", "copy"]):
        raise ValueError("a workflow has a tag step, a copy step, or a tag step then a copy step")
    return steps


Steps = Annotated[list[Step], AfterValidator(_one_of_each)]
Filter = Annotated[
    Match | None,
    AfterValidator(lambda match: match and _whole_clips(match)),
    Field(description="Only these files. Default: everything selected."),
]
Destinations = Annotated[
    list[Label],
    Field(max_length=8, description="Labels the launcher selects at the start, e.g. NAS."),
]


class WorkflowBody(Body):
    label: Label
    filter: Filter = None
    steps: Steps
    destinations: Destinations = Field(default_factory=list)
    verify_mode: VerifyMode = VerifyMode.VERIFIED_WITH_SOURCE
    extra_checksums: list[ExtraChecksum] = Field(
        default_factory=list, description="Made as well as xxh64."
    )

    @property
    def tag_rows(self) -> list[TagRow]:
        return [row for step in self.steps if isinstance(step, TagStep) for row in step.rows]

    @property
    def copy_rows(self) -> list[CopyRow]:
        return [row for step in self.steps if isinstance(step, CopyStep) for row in step.rows]
