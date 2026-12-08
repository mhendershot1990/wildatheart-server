"""Enum values stored as TEXT + CHECK constraint. Adding a value needs a migration."""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    PRODUCER = "producer"
    EDITOR = "editor"
    ASSISTANT = "assistant"
    VIEWER = "viewer"


class ApiKeyKind(StrEnum):
    OFFSHOOT_HOOK = "offshoot_hook"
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
    GENERIC = "generic"


class ProfileApp(StrEnum):
    """Which tools offer a path profile (dev-docs/02 path_profiles)."""

    LAUNCHER = "launcher"
    RESOLVE = "resolve"
    ANY = "any"


class AssetStatus(StrEnum):
    """A tool output's life: reserved by /paths/resolve, then written or failed."""

    RESERVED = "reserved"
    WRITTEN = "written"
    FAILED = "failed"
    DELETED = "deleted"
