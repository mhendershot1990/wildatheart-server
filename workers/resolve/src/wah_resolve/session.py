"""Connection to a running DaVinci Resolve Studio through its DaVinciResolveScript module."""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any, cast

from wah_resolve.api import Project, ProjectManager, ResolveApp

MODULE_DIRS = {
    "darwin": "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting",
    "win32": r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting",
    "linux": "/opt/resolve/Developer/Scripting",
}


class ResolveUnavailableError(RuntimeError):
    """Resolve or its scripting module can't be reached."""


class ResolveSession:
    """The Resolve app object plus the few lookups every step needs."""

    def __init__(self, app: ResolveApp, sleep: Callable[[float], None] = time.sleep) -> None:
        self.app = app
        self.sleep = sleep  # injected so tests don't wait on render polling

    @property
    def project_manager(self) -> ProjectManager:
        return self.app.GetProjectManager()

    def project(self) -> Project:
        """The currently open project; steps after open_project work in it."""
        project = self.project_manager.GetCurrentProject()
        if project is None:
            raise ResolveUnavailableError("no Resolve project is open")
        return project

    def const(self, name: str) -> Any:
        """A Resolve enum constant such as CLOUD_SYNC_NONE or AUDIO_SYNC_TIMECODE."""
        if not hasattr(self.app, name):
            raise ResolveUnavailableError(f"this Resolve has no constant {name}")
        return getattr(self.app, name)

    @classmethod
    def connect(cls) -> ResolveSession:
        """Attach to the local running Resolve (External scripting must be allowed)."""
        module = load_script_module()
        app = module.scriptapp("Resolve")
        if app is None:
            raise ResolveUnavailableError(
                "Resolve isn't running, or Preferences > System > General > "
                "External scripting using is not set to Local"
            )
        return cls(cast(ResolveApp, app))


def module_path() -> Path:
    """DaVinciResolveScript.py from RESOLVE_SCRIPT_API, else the platform's default install."""
    api_dir = os.environ.get("RESOLVE_SCRIPT_API")
    if not api_dir:
        platform = "win32" if sys.platform.startswith(("win", "cygwin")) else sys.platform
        api_dir = MODULE_DIRS.get(platform, MODULE_DIRS["linux"])
    return Path(api_dir) / "Modules" / "DaVinciResolveScript.py"


def load_script_module() -> ModuleType:
    """Import DaVinciResolveScript from PYTHONPATH or the README's documented locations."""
    try:
        import DaVinciResolveScript  # type: ignore[import-not-found] # pyright: ignore[reportMissingImports]

        return cast(ModuleType, DaVinciResolveScript)
    except ImportError:
        pass
    path = module_path()
    spec = importlib.util.spec_from_file_location("DaVinciResolveScript", path)
    if spec is None or spec.loader is None or not path.exists():
        raise ResolveUnavailableError(f"DaVinciResolveScript not found at {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["DaVinciResolveScript"] = module
    try:
        spec.loader.exec_module(module)
    except ImportError as exc:
        raise ResolveUnavailableError(f"fusionscript failed to load: {exc}") from exc
    # The module replaces itself in sys.modules with fusionscript.
    return sys.modules["DaVinciResolveScript"]
