"""SQLite snapshots, integrity checks, compression and hashing for backups."""

import hashlib
import shutil
import sqlite3
from compression import zstd
from contextlib import closing
from pathlib import Path

CHUNK = 1 << 20


class BackupError(RuntimeError):
    pass


def take_snapshot(db_path: Path, target: Path) -> None:
    """A consistent copy of a live database (never `cp` a live SQLite file)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("VACUUM INTO ?", (str(target),))


def verify_database(path: Path) -> str | None:
    """Integrity + foreign key check; returns the copy's Alembic revision."""
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise BackupError(f"integrity_check failed: {result}")
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise BackupError("foreign_key_check found violations")
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    return row[0] if row else None


def table_counts(path: Path) -> dict[str, int]:
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        return {t: conn.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables}  # noqa: S608 — names from sqlite_master


def compress(source: Path, target: Path) -> None:
    with source.open("rb") as src, zstd.open(target, "wb", level=19) as dst:
        shutil.copyfileobj(src, dst, CHUNK)


def decompress(source: Path, target: Path) -> None:
    with zstd.open(source, "rb") as src, target.open("wb") as dst:
        shutil.copyfileobj(src, dst, CHUNK)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def copy_verified(source: Path, target: Path, expected_sha: str) -> None:
    """Copy via a .partial file, rename into place, then re-hash the copy."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    shutil.copyfile(source, partial)
    partial.replace(target)
    if sha256_file(target) != expected_sha:
        raise BackupError(f"checksum mismatch after copying to {target}")
