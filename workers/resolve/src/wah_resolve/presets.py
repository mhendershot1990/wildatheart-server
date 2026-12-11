"""Render preset files from the server, cached on this worker.

Resolve can't tell us a preset's contents, so the worker remembers the sha256 of the file it
last imported per preset and re-imports (`force_import`) when the server's file changed
(dev-docs/10 What the API forced: preset freshness).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from wah_resolve.server import Json, Server


class PresetMismatchError(RuntimeError):
    """The downloaded preset file isn't the one the server's sha256 describes."""


@dataclass(frozen=True)
class PresetCache:
    folder: Path

    def _file(self, uuid: str) -> Path:
        return self.folder / f"{uuid}.xml"

    def _imported(self, uuid: str) -> Path:
        return self.folder / f"{uuid}.imported-sha256"

    def fetch(self, server: Server, uuid: str, sha256: str) -> Path:
        """The preset's XML on disk, downloaded when missing or changed on the server."""
        path = self._file(uuid)
        stamp = self.folder / f"{uuid}.sha256"
        if path.exists() and _read(stamp) == sha256:
            return path
        data = server.preset_file(uuid)
        if hashlib.sha256(data).hexdigest() != sha256:
            # A truncated or stale download must not be cached as the right file.
            raise PresetMismatchError(f"Preset {uuid} download doesn't match its sha256.")
        self.folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        stamp.write_text(sha256, encoding="utf-8")
        return path

    def needs_import(self, uuid: str, sha256: str) -> bool:
        return _read(self._imported(uuid)) != sha256

    def mark_imported(self, uuid: str, sha256: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self._imported(uuid).write_text(sha256, encoding="utf-8")


def _read(path: Path) -> str | None:
    return path.read_text(encoding="utf-8").strip() if path.exists() else None


def job_presets(detail: Json, server: Server, cache: PresetCache | None) -> dict[str, Json]:
    """The render presets a job's steps use, as spec `render_presets`. Without a cache (dry
    run) nothing is downloaded and Resolve's own preset of that name is assumed."""
    presets: dict[str, Json] = {}
    for step in detail["steps"]:
        if step["type"] != "render":
            continue
        options = step["options"]
        preset: Json = {
            "resolve_preset_name": options["resolve_preset_name"],
            "link_as_proxy": bool(options.get("link_as_proxy")),
        }
        sha = options.get("preset_file_sha256")
        if sha and cache is not None:
            uuid = options["preset_uuid"]
            preset["preset_file"] = str(cache.fetch(server, uuid, sha))
            preset["force_import"] = cache.needs_import(uuid, sha)
        presets[options["preset"]] = preset
    return presets


def remember_imports(detail: Json, cache: PresetCache, rendered: set[int]) -> None:
    """After render steps ran, their preset files count as imported into this Resolve."""
    for step in detail["steps"]:
        options = step["options"]
        sha = options.get("preset_file_sha256")
        if step["index"] in rendered and sha:
            cache.mark_imported(options["preset_uuid"], sha)
