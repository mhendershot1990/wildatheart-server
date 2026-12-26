"""Request/response models for workflows (dev-docs/04 Workflows)."""

import datetime as dt
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from wah_server.models.config_bodies import WorkflowBody
from wah_server.models.config_bodies.base import KEY, Label
from wah_server.models.config_bodies.matching import ClipMatch, Match
from wah_server.models.config_bodies.workflows import Destinations, Step, Steps
from wah_server.models.enums import ExtraChecksum, VerifyMode, WorkflowKind
from wah_server.schemas.common import NotNull
from wah_server.schemas.users import Strict


class _Key(Strict):
    key: str = Field(pattern=KEY)


class WorkflowCreate(WorkflowBody, _Key):
    """A new workflow; the key comes first in exported files."""


class WorkflowUpdate(Strict):
    """Only the keys sent change; `steps` replaces the whole list."""

    label: Annotated[Label | None, NotNull] = None
    filter: ClipMatch = None
    steps: Annotated[Steps | None, NotNull] = None
    destinations: Annotated[Destinations | None, NotNull] = None
    verify_mode: Annotated[VerifyMode | None, NotNull] = None
    extra_checksums: Annotated[list[ExtraChecksum] | None, NotNull] = None


class WorkflowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str | None  # null: studio-wide
    key: str
    kind: WorkflowKind | None  # worked out from the steps; null while it has none
    label: str
    filter: Match | None
    steps: list[Step]
    destinations: list[str]
    verify_mode: VerifyMode
    extra_checksums: list[ExtraChecksum]
    archived_at: dt.datetime | None
    version: int
