"""Body of a workflow: saved, ordered steps saying what happens to which files (dev-docs/03)."""

from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from wah_server.models.config_bodies.base import KEY, PATH_TEMPLATE_KEY, Body, Label
from wah_server.models.config_bodies.matching import ClipMatch, Match, whole_clips
from wah_server.models.config_bodies.resolve_steps import (
    BuildTimelineStep,
    ImportStep,
    OpenProjectStep,
    RenderStep,
    ResolveStep,
    SyncAudioStep,
    check_order,
)
from wah_server.models.enums import (
    ExtraChecksum,
    KeepFolders,
    MatchRole,
    VerifyMode,
    WorkflowKind,
)

MAX_ROWS = 200
PathTemplateKeys = Annotated[
    list[Annotated[str, StringConstraints(pattern=PATH_TEMPLATE_KEY)]],
    Field(max_length=8, description="Path templates of type `copy`, each on another location."),
]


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
            whole_clips(self.match)
        return self


class CopyRow(Body):
    """match → one or more `copy` path templates, or match → leave in place."""

    match: Match
    path_templates: PathTemplateKeys = Field(default_factory=list)
    in_place: bool = False
    keep: KeepFolders = Field(
        default=KeepFolders.ALL,
        description="`all`: the source's folders are kept, from the folder `match.path` names "
        "(else from the top). `together`: only what must stay together.",
    )

    @model_validator(mode="after")
    def _copies_or_leaves(self) -> CopyRow:
        if bool(self.path_templates) == self.in_place:
            raise ValueError("a copy row either gives path templates or leaves files in place")
        whole_clips(self.match)
        return self


class TagStep(Body):
    type: Literal["tag"]
    rows: list[TagRow] = Field(max_length=MAX_ROWS, description="The first match wins.")


class CopyStep(Body):
    type: Literal["copy"]
    rows: list[CopyRow] = Field(max_length=MAX_ROWS, description="The first match wins.")


CopyRows = Annotated[list[CopyRow], Field(max_length=MAX_ROWS)]
Step = Annotated[
    TagStep
    | CopyStep
    | OpenProjectStep
    | ImportStep
    | SyncAudioStep
    | BuildTimelineStep
    | RenderStep,
    Field(discriminator="type"),
]


def _in_order(steps: list[Step]) -> list[Step]:
    """Tag and Copy first, then the Resolve steps; either part may be missing."""
    ingest = [step.type for step in steps if isinstance(step, TagStep | CopyStep)]
    if ingest not in ([], ["tag"], ["copy"], ["tag", "copy"]):
        raise ValueError("a workflow has at most one tag step, then at most one copy step")
    if [step.type for step in steps[: len(ingest)]] != ingest:
        raise ValueError("the tag and copy steps come before the Resolve steps")
    check_order(resolve_part(steps))
    return steps


def resolve_part(steps: Sequence[Step]) -> list[ResolveStep]:
    """The steps DaVinci Resolve runs."""
    return [step for step in steps if not isinstance(step, TagStep | CopyStep)]


Steps = Annotated[list[Step], Field(max_length=20), AfterValidator(_in_order)]
Destinations = Annotated[
    list[Label],
    Field(
        max_length=8,
        description="What the launcher selects at the start: `Locations`, or a drive by its name.",
    ),
]


class WorkflowBody(Body):
    label: Label
    filter: ClipMatch = None
    steps: Steps
    destinations: Destinations = Field(default_factory=list)
    verify_mode: VerifyMode = VerifyMode.VERIFIED_WITH_SOURCE
    extra_checksums: list[ExtraChecksum] = Field(
        default_factory=list, description="Made as well as xxh64."
    )

    @property
    def kind(self) -> WorkflowKind | None:
        """Worked out from the steps; None while it has none."""
        resolve = bool(self.resolve_steps)
        if len(self.steps) > len(self.resolve_steps):
            return WorkflowKind.FULL if resolve else WorkflowKind.INGEST
        return WorkflowKind.RESOLVE if resolve else None

    @property
    def resolve_steps(self) -> list[ResolveStep]:
        return resolve_part(self.steps)

    @property
    def tag_rows(self) -> list[TagRow]:
        return [row for step in self.steps if isinstance(step, TagStep) for row in step.rows]

    @property
    def copy_rows(self) -> list[CopyRow]:
        return [row for step in self.steps if isinstance(step, CopyStep) for row in step.rows]
