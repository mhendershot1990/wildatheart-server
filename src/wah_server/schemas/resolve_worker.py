"""What Resolve workers send and get back: claim, heartbeat, steps, items, outputs."""

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from wah_server.models.resolve_enums import ResolveJobStatus, WorkerKind
from wah_server.schemas.resolve_jobs import UUID
from wah_server.schemas.users import Strict

FLAG = r"^[a-z][a-z0-9_]{1,31}$"
Reported = Literal["running", "completed", "failed", "skipped"]


class ClaimRequest(Strict):
    worker_kind: WorkerKind = Field(
        description="`headless`: jobs for this workstation; `headed`: `session` jobs for the "
        "signed-in user."
    )
    workstation: str | None = Field(
        default=None, pattern=UUID, description="Must match X-WAH-Workstation if sent."
    )
    user: str | None = Field(
        default=None, pattern=UUID, description="Headed: must be the signed-in user if sent."
    )
    cloud_ready: bool = Field(
        default=False, description="Resolve is signed in to Blackmagic Cloud."
    )
    resolve_version: str = Field(min_length=1, max_length=64)


class LeaseOut(BaseModel):
    status: ResolveJobStatus
    lease_expires_at: dt.datetime | None


class OutputDone(Strict):
    """A rendered file the worker finished writing (or couldn't)."""

    asset: str = Field(pattern=UUID, description="From POST …/outputs.")
    step: int = Field(ge=0, description="The render step that made it.")
    failed: bool = False
    size_bytes: int | None = Field(default=None, ge=0)
    checksum_algo: str | None = Field(default=None, max_length=16)
    checksum: str | None = Field(default=None, max_length=128)
    linked_in_resolve: bool = Field(
        default=False, description="LinkProxyMedia succeeded (presets with link_as_proxy)."
    )


class StepReport(Strict):
    status: Reported
    message: str | None = Field(default=None, max_length=2000)
    outputs: list[OutputDone] = Field(
        default_factory=list, description="Timeline renders (one output per day)."
    )


class ItemReport(Strict):
    status: Reported | None = None
    progress: float | None = Field(default=None, ge=0, le=1)
    flags: list[Annotated[str, Field(pattern=FLAG)]] = Field(
        default_factory=list,
        max_length=10,
        description="Added to the item's flags, e.g. `no_audio_match` after AutoSyncAudio.",
    )
    error: str | None = Field(default=None, max_length=2000)
    outputs: list[OutputDone] = Field(default_factory=list, max_length=10)


class OutputRequest(Strict):
    """Where to write one render: the server allocates the path (and version)."""

    step: int = Field(ge=0, description="Index of a `render` step.")
    item: str | None = Field(
        default=None, pattern=UUID, description="Per-clip renders: the video item."
    )
    ext: str = Field(pattern=r"^[A-Za-z0-9]{1,8}$", description="File extension, e.g. `mov`.")


class OutputOut(BaseModel):
    asset_uuid: str
    storage_root: str
    relative_path: str
    root_relative_path: str
    absolute_path: str = Field(description="On the worker's workstation, from its mounts.")
    version_number: int | None


class CompleteRequest(Strict):
    error: str | None = Field(
        default=None, max_length=2000, description="Set when the whole job failed."
    )
