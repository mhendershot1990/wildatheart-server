"""Enum values stored as TEXT + CHECK constraint. Adding a value needs a migration."""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    PRODUCER = "producer"
    EDITOR = "editor"
    ASSISTANT = "assistant"
    VIEWER = "viewer"


class TokenKind(StrEnum):
    """`session` is a person's login; the rest are API keys for tools."""

    SESSION = "session"
    COPY_AGENT = "copy_agent"
    RESOLVE_WORKER = "resolve_worker"
    MENUBAR = "menubar"
    SCRIPT = "script"


class WorkstationOS(StrEnum):
    MACOS = "macos"
    WINDOWS = "windows"
    LINUX = "linux"


class ProjectStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"
    DELETED = "deleted"


class CardStatus(StrEnum):
    """Is the card safe to format? Derived from its files and issues (dev-docs/02)."""

    REGISTERED = "registered"
    OFFLOADING = "offloading"
    SECURED = "secured"
    HAS_ISSUES = "has_issues"


class CardFormat(StrEnum):
    RED = "red"
    SONY_XAVC = "sony_xavc"
    SONY_XOCN = "sony_xocn"
    BRAW = "braw"
    CANON = "canon"
    ARRI = "arri"
    GENERIC = "generic"


class PathType(StrEnum):
    """What a path template is for (dev-docs/02 config)."""

    COPY = "copy"  # copied files, which keep their own names
    RENDER = "render"  # files a tool makes, which may get a file name
    FOLDER = "folder"  # a folder only: no files are registered through it


class FieldType(StrEnum):
    """What an admin-defined project field holds (dev-docs/02 config)."""

    TEXT = "text"
    DATE = "date"
    CHOICE = "choice"
    NUMBER = "number"


class VerifyMode(StrEnum):
    """How wah-copyd checks a copy. Only a verified one counts towards safe to format."""

    NONE = "none"  # file sizes only
    VERIFIED = "verified"  # reads every copy back
    VERIFIED_WITH_SOURCE = "verified_with_source"  # and the source again


class ExtraChecksum(StrEnum):
    """Checksums wah-copyd can make besides xxh64."""

    XXH3_64 = "xxh3_64"
    MD5 = "md5"
    SHA1 = "sha1"
    SHA256 = "sha256"
    C4 = "c4"


class PlanAction(StrEnum):
    """What a copy plan does with a file (dev-docs/03 Copy plans)."""

    COPY = "copy"
    SKIP = "skip"
    IN_PLACE = "in_place"
    WAIT = "wait"  # for a copy job


class PlanSource(StrEnum):
    """What gave a file its asset type: the user's tag, the workflow, or the automatic tags."""

    TAG = "tag"
    WORKFLOW = "workflow"
    AUTOMATIC = "automatic"


class KeepFolders(StrEnum):
    """Which of the source's folders a copy keeps below its path (dev-docs/03 Copy plans)."""

    ALL = "all"
    TOGETHER = "together"  # card layouts, RED clips, image sequences and Mac packages


class PlanState(StrEnum):
    PLANNED = "planned"
    NOT_PLANNED = "not_planned"
    IN_PLACE = "in_place"
    WAITING = "waiting"  # no copy job takes it yet


class FileRole(StrEnum):
    """A file's part in its clip (dev-docs/03 Grouping files into clips)."""

    ESSENCE = "essence"
    SIDECAR = "sidecar"
    AUDIO = "audio"
    STILL = "still"
    SYSTEM = "system"
    OTHER = "other"


class WorkflowKind(StrEnum):
    """What a workflow's steps do (dev-docs/02 workflow)."""

    INGEST = "ingest"  # tag, copy
    RESOLVE = "resolve"
    FULL = "full"  # both


class MatchRole(StrEnum):
    """What a row can match a file by."""

    VIDEO = "video"
    AUDIO = "audio"
    STILL = "still"
    SIDECAR = "sidecar"
    CARD_INDEX = "card_index"  # a card's own files, in no clip
    OTHER = "other"


class CopyStatus(StrEnum):
    """dev-docs/02 Card file."""

    EXPECTED = "expected"
    COPIED = "copied"
    SECURED = "secured"
    FAILED = "failed"
    MISSING = "missing"
    UNEXPECTED = "unexpected"
    NOT_PLANNED = "not_planned"
    PENDING_INDEX = "pending_index"
    WAITING = "waiting"  # for a copy job
    INDEXED = "indexed"


class AssetStatus(StrEnum):
    """Card assets: derived from their files. Tool outputs: reserved, then written or failed."""

    REGISTERED = "registered"
    COPYING = "copying"
    SECURED = "secured"
    PARTIAL = "partial"
    FAILED = "failed"
    MISSING = "missing"
    NOT_PLANNED = "not_planned"
    INDEXED = "indexed"
    RESERVED = "reserved"
    WRITTEN = "written"
    DELETED = "deleted"


class MetadataStatus(StrEnum):
    PENDING = "pending"
    EXTRACTED = "extracted"
    FAILED = "failed"
    UNSUPPORTED = "unsupported"


class MetadataSource(StrEnum):
    WAH_PROBE = "wah_probe"
    HEADER = "header"
    MANUAL = "manual"


class OffloadStatus(StrEnum):
    """A copy job's, and an offload's, which adds up its jobs' (dev-docs/02 lifecycles)."""

    REGISTERING = "registering"  # manifest pages arriving, not committed yet
    PENDING = "pending"
    QUEUED = "queued"
    NOT_STARTED = "not_started"
    COPYING = "copying"
    SUSPENDED = "suspended"
    STALLED = "stalled"
    RECONCILING = "reconciling"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"
    CANCELED = "canceled"


class DestinationState(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


class IssueKind(StrEnum):
    TRANSFER_FAILED = "transfer_failed"
    TRANSFER_CANCELED = "transfer_canceled"
    VERIFICATION_ISSUE = "verification_issue"
    MISSING_FILE = "missing_file"
    UNEXPECTED_FILE = "unexpected_file"
    SIZE_MISMATCH = "size_mismatch"
    CHECKSUM_MISMATCH = "checksum_mismatch"
    SOURCE_CHANGED = "source_changed"
    SOURCE_MANIFEST_MISMATCH = "source_manifest_mismatch"
    SOURCE_READ_ERROR = "source_read_error"
    VOLUME_REMOVED = "volume_removed"
    NOT_STARTED = "not_started"
    STALLED = "stalled"
    METADATA_FAILED = "metadata_failed"
    EVENT_SPOOLED_LATE = "event_spooled_late"


class InboxKind(StrEnum):
    """What a row of the inbox was received as (dev-docs/02 inbox)."""

    MANIFEST = "manifest"
    TRANSFER_LOG = "transfer_log"
    CLIP_METADATA = "clip_metadata"
    EVENT = "event"


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


class Resolution(StrEnum):
    RETRIED = "retried"
    ACCEPTED = "accepted"
    IGNORED = "ignored"
    AUTO_CLEARED = "auto_cleared"


class SoftwarePackage(StrEnum):
    """Builds the server publishes to the NAS for workstations (dev-docs/07)."""

    LAUNCHER = "launcher"
    RESOLVE_PLUGIN = "resolve_plugin"


class SoftwareStatus(StrEnum):
    AVAILABLE = "available"
    PROMOTED = "promoted"
    RETIRED = "retired"


class CatalogLinkKind(StrEnum):
    MADE_FROM = "made_from"
    USED_IN = "used_in"


class CatalogAssetStatus(StrEnum):
    RESERVED = "reserved"  # a tool asked for its path and hasn't written the file yet
    ACTIVE = "active"
    DELETED = "deleted"


class CatalogFileStatus(StrEnum):
    RESERVED = "reserved"  # a tool is about to write it
    PRESENT = "present"
    DISPUTED = "disputed"  # another asset already has a file at this path
    DELETED = "deleted"
