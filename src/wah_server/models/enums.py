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
