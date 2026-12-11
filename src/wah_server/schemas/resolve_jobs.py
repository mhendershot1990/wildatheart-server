"""Sending clips to Resolve and reading jobs back (dev-docs/04 Resolve jobs)."""

import datetime as dt
from typing import Any

from pydantic import BaseModel, Field, model_validator

from wah_server.models.resolve_enums import (
    AudioSources,
    JobItemRole,
    JobItemStatus,
    JobTarget,
    ResolveDbType,
    ResolveJobStatus,
    ResolveProjectKind,
    WorkerKind,
)
from wah_server.schemas.resolve_config import KEY
from wah_server.schemas.users import Strict

UUID = r"^[0-9a-f-]{36}$"


class TargetIn(Strict):
    kind: JobTarget = JobTarget.WORKSTATION
    workstation: str | None = Field(
        default=None, pattern=UUID, description="`workstation`: default the caller's machine."
    )
    user: str | None = Field(
        default=None, pattern=UUID, description="`session`: default the caller."
    )


class JobSend(Strict):
    """Clips and/or whole rolls; one job is created per shoot day."""

    project: str = Field(pattern=UUID)
    recipe: str = Field(pattern=KEY, description="Job recipe key.")
    clips: list[str] = Field(default_factory=list, max_length=5000)
    rolls: list[str] = Field(default_factory=list, max_length=200)
    target: TargetIn = Field(default_factory=TargetIn)
    resolve_project: str | None = Field(
        default=None, pattern=KEY, description="Resolve project key; default the main one."
    )
    audio_sources: AudioSources | None = Field(
        default=None, description="Override the recipe's default (all recorders or one)."
    )
    primary_recorder: str | None = Field(
        default=None,
        max_length=100,
        description="With `primary`: a recorder's camera label (else its roll name).",
    )
    priority: int = Field(default=0, ge=-10, le=10)

    @model_validator(mode="after")
    def _something_to_send(self) -> JobSend:
        if not self.clips and not self.rolls:
            raise ValueError("send at least one clip or roll")
        return self


class JobItemOut(BaseModel):
    uuid: str
    clip_uuid: str
    clip_name: str
    role: JobItemRole
    roll: str
    camera: str | None
    recorder: str | None
    start_tc: str | None
    fps: str | None
    duration_frames: int | None
    bin: str = Field(description="Bin path: the clip's folder under the project folder.")
    files: list[str] = Field(description="Essence files, relative to the project folder.")
    status: JobItemStatus
    progress: float | None
    flags: list[str]
    error: str | None


class ResolveProjectRef(BaseModel):
    """Everything a worker needs to open the job's Resolve project."""

    key: str
    kind: ResolveProjectKind
    project_name: str
    create_if_missing: bool
    db_type: ResolveDbType | None
    db_name: str | None
    db_ip: str | None
    folder_path: str | None
    cloud_media_path: str | None = Field(
        description="On the calling workstation (cloud only); null without a workstation."
    )
    cloud_sync_mode: str | None
    cloud_is_collab: bool | None
    cloud_first_load_media_path: str | None = Field(
        description="What this workstation's first load used, if it loaded it before."
    )


class JobOut(BaseModel):
    uuid: str
    project_uuid: str
    project_code: str
    shoot_day_uuid: str
    day_number: int
    session: str
    day_date: dt.date | None
    recipe_key: str
    resolve_project_key: str
    target: JobTarget
    target_workstation_uuid: str | None
    target_user_uuid: str | None
    status: ResolveJobStatus
    current_step: int | None
    steps: list[dict[str, Any]]
    audio_sources: AudioSources | None
    primary_recorder: str | None
    priority: int
    attempts: int
    max_attempts: int
    lease_expires_at: dt.datetime | None
    claimed_by_workstation_uuid: str | None
    worker_kind: WorkerKind | None
    resolve_version: str | None
    started_at: dt.datetime | None
    completed_at: dt.datetime | None
    error: str | None
    created_at: dt.datetime
    item_counts: dict[str, int]


class JobDetail(JobOut):
    resolve_project: ResolveProjectRef
    project_folder: str | None = Field(
        description="The project folder on the calling workstation; null if not mounted."
    )
    items: list[JobItemOut]


class SendResult(BaseModel):
    jobs: list[JobOut] = Field(description="One job per shoot day.")
