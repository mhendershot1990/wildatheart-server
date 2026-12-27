"""Request/response models for offload registration and plans (dev-docs/04 Offloads)."""

import datetime as dt
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from wah_server.models.config_bodies.base import PATH_TEMPLATE_KEY
from wah_server.models.config_bodies.workflows import CopyRow, CopyRows
from wah_server.models.enums import (
    DestinationState,
    ExtraChecksum,
    OffloadStatus,
    PlanAction,
    PlanState,
    VerifyMode,
)
from wah_server.models.resolve_enums import ResolvePart
from wah_server.schemas.common import NotNull
from wah_server.schemas.projects import RelativePath
from wah_server.schemas.resolve_jobs import SendOptions
from wah_server.schemas.rolls import ROLL_NAME
from wah_server.schemas.tags import FileTag, Tags
from wah_server.schemas.users import Strict

PAGE_LINES = 2000
MAX_EXCLUDED = 10_000
AbsolutePath = Annotated[str, Field(min_length=1, max_length=1000, pattern=r"^/")]


class DestinationRequest(Strict):
    """`locations`: each file goes to the locations of its paths. `shuttle`: a drive that gets
    every file, in one folder per location or as its own path template says."""

    kind: Literal["locations", "shuttle"]
    label: str | None = Field(default=None, min_length=1, max_length=100)
    path_template: str | None = Field(
        default=None,
        pattern=PATH_TEMPLATE_KEY,
        description="Shuttle drives: a path template of type `copy`, from the top of the drive.",
    )
    volume_path: AbsolutePath | None = Field(
        default=None, description="Shuttle drives: the mounted volume on this workstation."
    )

    @model_validator(mode="after")
    def _only_a_shuttle_has_details(self) -> DestinationRequest:
        details = (self.label, self.volume_path)
        if self.kind == "shuttle" and None in details:
            raise ValueError("a shuttle destination needs label and volume_path")
        if self.kind == "locations" and any((*details, self.path_template)):
            raise ValueError("only a shuttle destination has details")
        return self


def _each_once(destinations: list[DestinationRequest]) -> list[DestinationRequest]:
    labels = {d.label for d in destinations}
    volumes = {(d.volume_path or "").rstrip("/") for d in destinations}
    if min(len(labels), len(volumes)) < len(destinations):
        raise ValueError("a destination can be picked once")
    return destinations


DestinationRequests = Annotated[
    list[DestinationRequest], Field(min_length=1, max_length=8), AfterValidator(_each_once)
]


Excluded = Annotated[
    list[RelativePath],
    Field(
        default_factory=list,
        max_length=MAX_EXCLUDED,
        description="Card-relative files or folders not to copy. A clip with any excluded "
        "file is skipped whole; the files stay registered as not_planned.",
    ),
]


class CopyJobRequest(Strict):
    """One copy job: what a workflow takes, or what is picked by hand."""

    workflow: str | None = Field(
        default=None, description="A saved workflow. Null: the files placed by hand."
    )
    destinations: DestinationRequests
    verify_mode: VerifyMode | None = Field(
        default=None, description="Default: the workflow's, else verified_with_source."
    )
    extra_checksums: list[ExtraChecksum] | None = Field(
        default=None, description="Made as well as xxh64. Default: the workflow's."
    )
    resolve: SendOptions | None = Field(
        default=None,
        description="A Full workflow: send its clips to Resolve once this copy is verified. "
        "Null: only copy.",
    )


def _one_job_each(jobs: list[CopyJobRequest]) -> list[CopyJobRequest]:
    if len({job.workflow for job in jobs}) < len(jobs):
        raise ValueError("a workflow has one job; so do the files placed by hand")
    return jobs


Jobs = Annotated[
    list[CopyJobRequest], Field(min_length=1, max_length=20), AfterValidator(_one_job_each)
]


class OffloadStart(Strict):
    project: str
    roll_name: str | None = Field(
        default=None,
        pattern=ROLL_NAME,
        description="Default: volume_name, else the source folder's name, made unique in the "
        "project.",
    )
    exclude: Excluded
    tags: Tags = Field(default_factory=dict)
    copy_rows: CopyRows = Field(
        default_factory=list, description="Picked by hand; they go before a workflow's."
    )
    jobs: Jobs
    camera_uuid: str | None = None
    shoot_day_uuid: str | None = None
    source_root: AbsolutePath
    volume_name: str | None = Field(default=None, max_length=255)
    volume_uuid: str | None = Field(default=None, max_length=64)
    file_count: int = Field(ge=0)
    bytes: int = Field(ge=0)
    reoffload: bool = False


class OffloadUpdate(Strict):
    """Fill in what the plan needs before commit; only the keys sent change (null clears)."""

    roll_name: Annotated[str | None, NotNull] = Field(default=None, pattern=ROLL_NAME)
    camera_uuid: str | None = None
    shoot_day_uuid: str | None = None
    jobs: Annotated[Jobs | None, NotNull] = None
    copy_rows: Annotated[CopyRows | None, NotNull] = None
    exclude: Annotated[list[RelativePath] | None, NotNull] = Field(
        default=None, max_length=MAX_EXCLUDED
    )
    tags: Annotated[Tags | None, NotNull] = None


class JobsAdded(Strict):
    """More copy jobs for files of a registered offload that no job has taken yet."""

    # May be empty, to only skip what is left.
    jobs: Annotated[list[CopyJobRequest], Field(max_length=20), AfterValidator(_one_job_each)]
    exclude: Annotated[list[RelativePath] | None, NotNull] = Field(
        default=None, max_length=MAX_EXCLUDED
    )
    tags: Annotated[Tags | None, NotNull] = None
    copy_rows: Annotated[CopyRows | None, NotNull] = None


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
    path_template: str | None = Field(
        validation_alias="path_template_key", description="A shuttle drive's own, if picked."
    )
    destination_path: str
    absolute_destination_path: str
    attempt: int
    state: DestinationState | None
    copyd_destination_id: str | None


class CopydOptions(BaseModel):
    """Passed on to wah-copyd's `startJob` as they are."""

    verifyMode: str  # noqa: N815 — wah-copyd's name
    hashAlgos: list[str]  # noqa: N815


class CopyJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str = Field(description="Send it to wah-copyd as `externalRef`.")
    offload_uuid: str
    workflow: str | None = Field(validation_alias="workflow_uuid", description="Null: by hand.")
    label: str
    status: OffloadStatus
    verify_mode: VerifyMode
    extra_checksums: list[ExtraChecksum]
    copyd_options: CopydOptions
    planned_file_count: int
    planned_bytes: int
    copyd_job_id: str | None
    to_locations: bool
    resolve_part: ResolvePart | None = Field(description="Null: nothing goes to Resolve.")
    resolve_error: str | None = Field(description="Why the Resolve part wasn't sent.")
    started_at: dt.datetime | None
    completed_at: dt.datetime | None
    destinations: list[DestinationOut] = Field(description="The locations are added at the commit.")


class OffloadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    project_uuid: str
    roll_uuid: str = Field(validation_alias="uuid", description="The offload's own uuid.")
    roll_name: str = Field(validation_alias="name")
    camera_uuid: str | None
    shoot_day_uuid: str | None
    status: OffloadStatus
    copy_rows: list[CopyRow]
    exclude: list[str] = Field(validation_alias="excluded_paths")
    tags: dict[str, FileTag]
    source_root: str
    is_reoffload: bool
    expected_file_count: int
    expected_bytes: int
    planned_file_count: int
    planned_bytes: int
    waiting_file_count: int = Field(description="Files no copy job has taken yet.")
    created_at: dt.datetime
    jobs: list[CopyJobOut]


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
    asset_type: str | None  # null only for skipped files
    # Destination root (absolute_destination_path) → the file's path under it. One it doesn't
    # go to is left out.
    targets: dict[str, str]


class PlanPage(BaseModel):
    page: int
    pages: int
    lines: list[PlanLine]
