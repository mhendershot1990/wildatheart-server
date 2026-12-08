"""`wah-menubar install`: store the API key, write the LaunchAgent and load it (dev-docs/07 §9)."""

import getpass
import os
import plistlib
import subprocess
import sys
from pathlib import Path
from typing import Any

from wah_server.menubar import keychain

LABEL = "com.wildatheart.wah-menubar"


def agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def launch_agent(program: Path, environment: dict[str, str]) -> dict[str, Any]:
    """Start at login in the GUI session; don't restart after Quit."""
    agent: dict[str, Any] = {
        "Label": LABEL,
        "ProgramArguments": [str(program)],
        "RunAtLoad": True,
        "KeepAlive": False,
        "LimitLoadToSessionType": "Aqua",
        "ProcessType": "Interactive",
        "StandardErrorPath": str(Path.home() / "Library" / "Logs" / "wah-menubar.log"),
    }
    if environment:
        agent["EnvironmentVariables"] = environment
    return agent


def _write_agent(agent: dict[str, Any]) -> Path:
    path = agent_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        plistlib.dump(agent, f)
    return path


def _load_agent(path: Path) -> None:
    domain = f"gui/{os.getuid()}"
    # Unload a previous install first; failing because none is loaded is fine.
    subprocess.run(["/bin/launchctl", "bootout", f"{domain}/{LABEL}"], check=False)
    subprocess.run(["/bin/launchctl", "bootstrap", domain, str(path)], check=True)


def install() -> int:
    key = getpass.getpass("menubar API key (admin:read + admin:backup): ").strip()
    try:
        keychain.store_api_key(key)
    except (ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    program = Path(sys.executable).parent / "wah-menubar"  # the venv's entry point script
    url = os.environ.get("WAH_MENUBAR_URL")
    path = _write_agent(launch_agent(program, {"WAH_MENUBAR_URL": url} if url else {}))
    _load_agent(path)
    print(f"Key stored in the login Keychain. LaunchAgent {path} loaded.")
    return 0
