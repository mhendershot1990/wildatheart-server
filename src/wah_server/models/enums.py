"""Enum values stored as TEXT + CHECK constraint. Adding a value needs a migration."""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    PRODUCER = "producer"
    EDITOR = "editor"
    ASSISTANT = "assistant"
    VIEWER = "viewer"


class ApiKeyKind(StrEnum):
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


class RollStatus(StrEnum):
    """Derived from the roll's offloads, files and issues (dev-docs/02 Roll lifecycle)."""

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


class ProfileApp(StrEnum):
    """Which tools offer a path profile (dev-docs/02 path_profiles)."""

    LAUNCHER = "launcher"
    RESOLVE = "resolve"
    ANY = "any"


class ProfileScope(StrEnum):
    """Where a path profile's folder lives on its storage root (dev-docs/02 path_profiles)."""

    PROJECT = "project"  # under the project folder
    ROOT = "root"  # directly under the storage root, e.g. a shared proxy cache


class FieldType(StrEnum):
    """What an admin-defined project field holds (dev-docs/02 project_fields)."""

    TEXT = "text"
    DATE = "date"
    CHOICE = "choice"
    NUMBER = "number"


class AssetStatus(StrEnum):
    """A tool output's life: reserved by /paths/resolve, then written or failed."""

    RESERVED = "reserved"
    WRITTEN = "written"
    FAILED = "failed"
    DELETED = "deleted"


class PlanAction(StrEnum):
    """What a copy rule does with a clip (dev-docs/03 Copy plans)."""

    COPY = "copy"
    SKIP = "skip"
    IN_PLACE = "in_place"


class PlanSource(StrEnum):
    """Who chose a plan row's profile: the user's override, a copy rule, or the built-in default."""

    OVERRIDE = "override"
    RULE = "rule"
    DEFAULT = "default"


class PlanState(StrEnum):
    PLANNED = "planned"
    NOT_PLANNED = "not_planned"
    IN_PLACE = "in_place"


class FileRole(StrEnum):
    """A file's part in its clip (dev-docs/03 Grouping files into clips)."""

    ESSENCE = "essence"
    SIDECAR = "sidecar"
    AUDIO = "audio"
    STILL = "still"
    SYSTEM = "system"
    OTHER = "other"


class CopyStatus(StrEnum):
    """dev-docs/02 Media file lifecycle."""

    EXPECTED = "expected"
    COPIED = "copied"
    SECURED = "secured"
    FAILED = "failed"
    MISSING = "missing"
    UNEXPECTED = "unexpected"
    NOT_PLANNED = "not_planned"
    PENDING_INDEX = "pending_index"
    INDEXED = "indexed"


class ClipStatus(StrEnum):
    """Derived from the clip's files (dev-docs/02 Clip lifecycle)."""

    REGISTERED = "registered"
    COPYING = "copying"
    SECURED = "secured"
    PARTIAL = "partial"
    FAILED = "failed"
    MISSING = "missing"
    NOT_PLANNED = "not_planned"
    INDEXED = "indexed"


class MetadataStatus(StrEnum):
    PENDING = "pending"
    EXTRACTED = "extracted"
    FAILED = "failed"
    UNSUPPORTED = "unsupported"


class MetadataSource(StrEnum):
    WAH_PROBE = "wah_probe"
    HEADER = "header"
    MANUAL = "manual"


class OffloadLayout(StrEnum):
    """Where an offload copies to (dev-docs/03 Copy plans)."""

    RULES = "rules"  # copy rules and their path profiles decide each clip's folder
    AS_IS = "as_is"  # the source's own structure, under the project root (or a folder in it)


class OffloadStatus(StrEnum):
    """dev-docs/02 Offload lifecycle."""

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
