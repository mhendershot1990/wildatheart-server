"""Turn a claimed job (the server's JobDetail) into the worker's job spec.

Item uuids become clip ids, so every per-item result maps straight back to
PATCH /resolve-jobs/{job}/items/{item}. Render outputs are added later, per render step,
once the server has allocated their paths (outputs.py).
"""

from __future__ import annotations

import datetime as dt
import posixpath
from collections.abc import Sequence
from typing import Any

from wah_resolve.spec import Job, Json, SpecError, parse_job

DB_TYPES = {"disk": "Disk", "postgresql": "PostgreSQL"}


def to_spec(detail: Json, presets: dict[str, Json] | None = None) -> Job:
    """The job spec for a claimed job; `presets` are the render presets by key (presets.py)."""
    root = detail.get("project_folder")
    if not root:
        raise SpecError("this workstation doesn't mount the project's storage root")
    items: list[Json] = detail["items"]
    names = timeline_names(detail)
    sync = next((s["index"] for s in detail["steps"] if s["type"] == "sync_audio"), None)
    return parse_job(
        {
            "id": detail["uuid"],
            "project_code": detail["project_code"],
            "project_root": root,
            "session": detail["session"],
            "date": detail.get("day_date") or dt.date.today().isoformat(),
            "resolve_project": project_ref(detail["resolve_project"]),
            "clips": [_video(i) for i in items if i["role"] == "video"],
            "audio_clips": [_audio(i, sync) for i in items if i["role"] == "audio"],
            "audio_sources": detail.get("audio_sources") or "all",
            "primary_recorder": detail.get("primary_recorder"),
            "steps": [worker_step(s, names, detail["items"]) for s in detail["steps"]],
            "render_presets": presets or {},
        }
    )


def project_ref(ref: Json) -> Json:
    """The server's ResolveProjectRef in the spec's field names."""
    if ref["kind"] == "cloud":
        return {
            "kind": "cloud",
            "project_name": ref["project_name"],
            "create_if_missing": ref["create_if_missing"],
            "cloud_media_path": ref.get("cloud_media_path") or "",
            "cloud_sync_mode": ref.get("cloud_sync_mode") or "none",
            "cloud_is_collab": bool(ref.get("cloud_is_collab")),
        }
    return {
        "kind": "local",
        "project_name": ref["project_name"],
        "create_if_missing": ref["create_if_missing"],
        "db_type": DB_TYPES.get(ref.get("db_type") or "disk", "Disk"),
        "db_name": ref.get("db_name"),
        "db_ip": ref.get("db_ip"),
        "folder_path": ref.get("folder_path") or "",
    }


def clip_path(files: Sequence[str | None]) -> str:
    """One file's absolute path; an image sequence (many files in one folder) is its folder,
    which Resolve imports as one clip."""
    if not files:
        raise SpecError("a job item has no essence files")
    paths = [path for path in files if path]
    if len(paths) < len(files):
        raise SpecError("this workstation doesn't mount the location of a clip's files")
    if len(paths) == 1:
        return paths[0]
    folders = {posixpath.dirname(p) for p in paths}
    if len(folders) != 1:
        raise SpecError(f"a clip's files span several folders: {sorted(folders)[:2]}")
    return folders.pop()


def _common(item: Json) -> Json:
    return {
        "id": item["uuid"],
        "path": clip_path(item["files"]),
        "folder": item["bin"],
        "timecode": item.get("start_tc"),
        "fps": item.get("fps"),
        "duration_frames": item.get("duration_frames"),
    }


def _video(item: Json) -> Json:
    camera = item.get("camera") or item["roll"]
    return {**_common(item), "camera": camera, "roll": item["roll"]}


def _audio(item: Json, sync: int | None) -> Json:
    """Without a sync step, all audio goes on the timeline."""
    recorder = item.get("recorder") or item.get("camera") or item["roll"]
    used = sync is None or sync in item["steps"]
    return {**_common(item), "recorder": recorder, "sync": used}


def worker_step(step: Json, names: Json, items: list[Json]) -> Json:
    """A job step with worker options; `names` are the day timeline's name and bin, which a
    render step's `_render` timeline follows. A per-clip render only takes its own `items`."""
    kind: str = step["type"]
    options: dict[str, Any] = step.get("options") or {}
    if kind == "sync_audio":
        return {"type": kind, "options": _sync_options(options)}
    if kind == "build_timeline":
        return {"type": kind, "options": names}
    if kind == "render":
        render = {
            "preset": options["preset"],
            "output": options["per"],
            "link_as_proxy": options["link_as_proxy"],
            "clips": [item["uuid"] for item in items if step["index"] in item["steps"]],
        }
        return {"type": kind, "options": render | names}
    return {"type": kind, "options": {}}  # open_project and import: the job says it all


def _sync_options(options: Json) -> Json:
    return {
        "mode": options.get("mode", "timecode"),
        "channel": options.get("channel", "auto"),
        "retain_embedded_audio": bool(options.get("retain_embedded_audio")),
        "retain_video_metadata": bool(options.get("retain_video_metadata")),
    }


def timeline_names(detail: Json) -> Json:
    """The day timeline's name and bin (filled in by the server) as worker templates."""
    for step in detail["steps"]:
        if step["type"] == "build_timeline":
            options = step["options"]
            return {
                "name_template": _literal(options["name"]),
                "bin_template": _literal(options["bin"]),
            }
    return {}


def _literal(text: str) -> str:
    """Already filled by the server: escape braces so the worker's templating keeps it as is."""
    return text.replace("{", "{{").replace("}", "}}")
