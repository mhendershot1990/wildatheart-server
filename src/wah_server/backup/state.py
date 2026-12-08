"""The last backup result, kept in a small JSON file next to the database (read by /health)."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class BackupState:
    last_attempt_at: str | None = None
    last_success_at: str | None = None
    last_ok: bool | None = None
    last_file: str | None = None
    last_error: str | None = None


def read_state(path: Path) -> BackupState:
    try:
        return BackupState(**json.loads(path.read_text()))
    except FileNotFoundError, json.JSONDecodeError, TypeError:
        return BackupState()


def write_state(path: Path, state: BackupState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(state), indent=2))
    tmp.replace(path)
