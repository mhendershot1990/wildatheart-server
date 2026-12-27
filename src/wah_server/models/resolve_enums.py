"""Resolve job enums, stored as TEXT + CHECK like every enum (dev-docs/10)."""

from enum import StrEnum


class ResolveProjectKind(StrEnum):
    """Where a Resolve project lives (dev-docs/02 config)."""

    LOCAL = "local"  # a Disk or PostgreSQL project library
    CLOUD = "cloud"  # a Blackmagic Cloud project


class ResolveDbType(StrEnum):
    """A local project library's type; Resolve's own names are `Disk` and `PostgreSQL`."""

    DISK = "disk"
    POSTGRESQL = "postgresql"


class CloudSyncMode(StrEnum):
    """Blackmagic Cloud media sync on first load (Resolve's CLOUD_SYNC_*)."""

    NONE = "none"
    PROXY_ONLY = "proxy_only"
    PROXY_AND_ORIG = "proxy_and_orig"


class StepType(StrEnum):
    """The fixed vocabulary of Resolve steps (dev-docs/10 Steps)."""

    OPEN_PROJECT = "open_project"
    IMPORT = "import"
    SYNC_AUDIO = "sync_audio"
    BUILD_TIMELINE = "build_timeline"
    RENDER = "render"


class StepStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class JobTarget(StrEnum):
    """Which worker may claim a Resolve job."""

    WORKSTATION = "workstation"  # the headless worker on one workstation
    SESSION = "session"  # one user's open Resolve (the plugin)
    ANY_RENDER_NODE = "any_render_node"  # any workstation flagged as a render node


class WorkerKind(StrEnum):
    HEADLESS = "headless"
    HEADED = "headed"


class ResolvePart(StrEnum):
    """The Resolve part of a Full workflow's copy job."""

    WAITING = "waiting"  # for the copy to be verified
    SENT = "sent"
    NOT_SENT = "not_sent"  # refused when its turn came; `resolve_error` says why


class ResolveJobStatus(StrEnum):
    """dev-docs/02 Resolve job lifecycle."""

    QUEUED = "queued"
    CLAIMED = "claimed"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    CANCELED = "canceled"


class JobItemStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class JobItemRole(StrEnum):
    """A video clip the job works on, or an audio clip matched to sync with it."""

    VIDEO = "video"
    AUDIO = "audio"


class AudioSources(StrEnum):
    """Sync against every recorder of the day, or one chosen recorder."""

    ALL = "all"
    PRIMARY = "primary"


class AudioFrom(StrEnum):
    """Where a sync step looks for audio."""

    SELECTION = "selection"  # only clips the user sent
    SAME_DAY = "same_day"  # every card of the shoot day
    SAME_ROLL = "same_roll"  # the cards the sent clips are from


class SyncMode(StrEnum):
    TIMECODE = "timecode"
    WAVEFORM = "waveform"


class RenderPer(StrEnum):
    CLIP = "clip"
    TIMELINE = "timeline"
