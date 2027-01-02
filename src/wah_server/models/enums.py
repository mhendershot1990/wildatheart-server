"""Enum values stored as TEXT + CHECK constraint. Adding a value needs a migration."""

from enum import StrEnum


class TokenKind(StrEnum):
    """`session` is a person's login; the rest are API keys for tools."""

    SESSION = "session"
    MENUBAR = "menubar"
    SCRIPT = "script"


class WorkstationOS(StrEnum):
    MACOS = "macos"
    WINDOWS = "windows"
    LINUX = "linux"


class SoftwarePackage(StrEnum):
    """Builds the server publishes to the NAS for workstations (dev-docs/07)."""

    LAUNCHER = "launcher"
    RESOLVE_PLUGIN = "resolve_plugin"


class SoftwareStatus(StrEnum):
    AVAILABLE = "available"
    PROMOTED = "promoted"
    RETIRED = "retired"


class LinkKind(StrEnum):
    MADE_FROM = "made_from"
    USED_IN = "used_in"


class AssetStatus(StrEnum):
    RESERVED = "reserved"  # a tool asked for its path and hasn't written the file yet
    ACTIVE = "active"
    DELETED = "deleted"


class FileStatus(StrEnum):
    RESERVED = "reserved"  # a tool is about to write it
    PRESENT = "present"
    DISPUTED = "disputed"  # another asset already has a file at this path
    DELETED = "deleted"
