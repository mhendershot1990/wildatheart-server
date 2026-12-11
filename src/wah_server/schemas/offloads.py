"""Request/response models for offload registration and plans (dev-docs/04 Offloads)."""

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wah_server.models.enums import (
    DestinationState,
    OffloadStatus,
    PlanAction,
    PlanState,
)
from wah_server.schemas.projects import RelativePath
from wah_server.schemas.rolls import ROLL_NAME
from wah_server.schemas.users import Strict

PAGE_LINES = 2000
AbsolutePath = Annotated[str, Field(min_length=1, max_length=1000, pattern=r"^/")]


class DestinationRequest(Strict):
    label: str = Field(min_length=1, max_length=100)
    kind: Literal["nas", "shuttle"]
    volume_path: AbsolutePath | None = Field(
        default=None, description="Shuttle drives: the mounted volume on this workstation."
    )

    @model_validator(mode="after")
    def _shuttle_needs_a_volume(self) -> DestinationRequest:
        if self.kind == "shuttle" and self.volume_path is None:
            raise ValueError("a shuttle destination needs volume_path")
        return self


class OffloadStart(Strict):
    project: str
    roll_name: str = Field(pattern=ROLL_NAME)
    camera_uuid: str | None = None
    shoot_day_uuid: str | None = None
    source_root: AbsolutePath
    volume_name: str | None = Field(default=None, max_length=255)
    volume_uuid: str | None = Field(default=None, max_length=64)
    destinations: list[DestinationRequest] = Field(min_length=1, max_length=8)
    file_count: int = Field(ge=0)
    bytes: int = Field(ge=0)
    reoffload: bool = False


class ManifestEntry(BaseModel):
    """One `wah-manifest/1` file line; extra keys (kind, clip hint) are ignored."""

    path: RelativePath
    size: int = Field(ge=0)
    mtime: str | None = Field(default=None, max_length=40)


class ManifestPage(Strict):
    page: int = Field(ge=1)
    lines: list[ManifestEntry] = Field(max_length=PAGE_LINES)


class ManifestCommit(Strict):
    pages: int = Field(ge=0)
    file_count: int = Field(ge=0)
    bytes: int = Field(ge=0)


class DestinationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    label: str
    destination_path: str
    absolute_destination_path: str
    attempt: int
    state: DestinationState | None
    copy_destination_id: str | None


class OffloadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str
    roll_uuid: str
    roll_name: str
    status: OffloadStatus
    source_root: str
    is_reoffload: bool
    expected_file_count: int
    expected_bytes: int
    planned_file_count: int
    planned_bytes: int
    copy_job_id: str | None
    started_at: dt.datetime | None
    completed_at: dt.datetime | None
    created_at: dt.datetime
    destinations: list[DestinationOut]


class CommitOut(BaseModel):
    offload: OffloadOut
    card_format: str
    clip_count: int
    files_by_plan_state: dict[PlanState, int]
    plan_pages: int


class PlanLine(BaseModel):
    path: str
    clip: str | None
    action: PlanAction
    asset_type: str
    target_folder: str | None
    target: str | None  # target_folder + "/" + path: wah-copyd's PlanStore reads this one


class PlanPage(BaseModel):
    page: int
    pages: int
    lines: list[PlanLine]
