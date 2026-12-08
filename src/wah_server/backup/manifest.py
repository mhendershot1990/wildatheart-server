"""manifest.jsonl in the backup folder: one line per backup kept there."""

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

Kind = Literal["hourly", "pre_migration", "manual"]
MANIFEST = "manifest.jsonl"


@dataclass(frozen=True)
class BackupRecord:
    file: str  # relative to the backup folder, e.g. 2026/12/wah-20261207-140500-b21d88.db.zst
    sha256: str
    bytes: int
    schema_rev: str | None
    server_version: str
    created_at: str  # ISO-8601 UTC
    kind: Kind

    @property
    def created(self) -> datetime:
        return datetime.fromisoformat(self.created_at)

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)


def read_manifest(backup_dir: Path) -> list[BackupRecord]:
    path = backup_dir / MANIFEST
    if not path.exists():
        return []
    lines = path.read_text().splitlines()
    return [BackupRecord(**json.loads(line)) for line in lines if line.strip()]


def append_record(backup_dir: Path, record: BackupRecord) -> None:
    backup_dir.mkdir(parents=True, exist_ok=True)
    with (backup_dir / MANIFEST).open("a") as f:
        f.write(record.to_json() + "\n")


def write_manifest(backup_dir: Path, records: list[BackupRecord]) -> None:
    tmp = backup_dir / (MANIFEST + ".tmp")
    tmp.write_text("".join(r.to_json() + "\n" for r in records))
    tmp.replace(backup_dir / MANIFEST)


def find_record(backup_dir: Path, file: Path) -> BackupRecord | None:
    """The manifest entry for a backup file, matched by its name."""
    return next((r for r in read_manifest(backup_dir) if Path(r.file).name == file.name), None)
