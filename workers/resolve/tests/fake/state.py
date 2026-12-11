"""Build a fake Resolve from a JSON starting state, and snapshot what a job did to it.

Both shapes are the conformance-case format documented in conformance/README.md.
"""

from __future__ import annotations

from typing import Any

from tests.fake.manager import FakeDatabase, FakeProjectManager, FakeResolve
from tests.fake.media import FakeClip, FakeFolder, FakeMediaPool
from tests.fake.project import FakeProject
from tests.fake.timeline import FakeTimeline, FakeTimelineItem

type Json = dict[str, Any]


def build_fake(state: Json) -> FakeResolve:
    fake = FakeResolve()
    world = fake.rec.world
    world.frames |= state.get("media_frames", {})
    world.missing_files |= set(state.get("missing_files", []))
    world.preset_files |= state.get("preset_files", {})
    pm = fake.pm
    pm.timeline_rate = state.get("new_project_timeline_rate", "24")
    for db in state.get("databases", []):
        pm.databases.setdefault((db["DbType"], db["DbName"]), FakeDatabase())
    if "current_database" in state:
        current = state["current_database"]
        pm.current_db = (current["DbType"], current["DbName"])
    for folder in state.get("folders", []):
        _add_folder(pm.db, folder)
    for spec in state.get("projects", []):
        _add_local(pm, spec)
    for spec in state.get("cloud_projects", []):
        pm.cloud[spec["name"]] = _project(fake, spec)
    return fake


def _add_folder(db: FakeDatabase, folder: str) -> None:
    parts = [p for p in folder.split("/") if p]
    for i in range(1, len(parts) + 1):
        db.folders.add("/".join(parts[:i]))


def _add_local(pm: FakeProjectManager, spec: Json) -> None:
    db_info = spec.get("database") or {"DbType": pm.current_db[0], "DbName": pm.current_db[1]}
    db = pm.databases.setdefault((db_info["DbType"], db_info["DbName"]), FakeDatabase())
    folder = spec.get("folder", "")
    _add_folder(db, folder)
    project = FakeProject(spec["name"], pm.rec, spec.get("timeline_rate", "24"))
    _fill(project, spec)
    db.projects[(folder, spec["name"])] = project


def _project(fake: FakeResolve, spec: Json) -> FakeProject:
    project = FakeProject(spec["name"], fake.rec, spec.get("timeline_rate", "24"))
    _fill(project, spec)
    return project


def _fill(project: FakeProject, spec: Json) -> None:
    project.presets |= set(spec.get("render_presets", []))
    for bin_path, paths in spec.get("bins", {}).items():
        folder = _ensure_preexisting_bin(project.pool, bin_path)
        rec = project.rec
        folder.clips += [FakeClip(p, rec.world.frames.get(p), True, rec=rec) for p in paths]
    for timeline in spec.get("timelines", []):
        made = project.add_timeline(timeline["name"], timeline.get("bin", ""))
        if made is not None:
            made.preexisting = True
    project.current_timeline = None


def _ensure_preexisting_bin(pool: FakeMediaPool, path: str) -> FakeFolder:
    folder = pool.root
    for name in [p for p in path.split("/") if p]:
        found = next((f for f in folder.subfolders if f.name == name), None)
        if found is None:
            found = FakeFolder(name, f"{folder.path}/{name}" if folder.path else name, True)
            folder.subfolders.append(found)
        folder = found
    return folder


def snapshot(fake: FakeResolve) -> Json:
    """Everything a conformance case can assert about the job's effect."""
    pm, rec = fake.pm, fake.rec
    project = pm.current
    out: Json = {
        "project": _project_ref(pm),
        "cloud_settings": pm.cloud_settings,
        "violations": list(rec.violations),
        "calls": rec.names(),
        "preset_imports": [a[0] for n, a in rec.calls if n == "Resolve.ImportRenderPreset"],
    }
    if project is None:
        return out
    return out | _project_snapshot(project)


def _project_ref(pm: FakeProjectManager) -> Json | None:
    if pm.current is None:
        return None
    if pm.current in pm.cloud.values():
        return {"kind": "cloud", "name": pm.current.name}
    folder = next(f for (f, _), p in pm.db.projects.items() if p is pm.current)
    db = {"DbType": pm.current_db[0], "DbName": pm.current_db[1]}
    return {"kind": "local", "name": pm.current.name, "folder": folder, "database": db}


def _project_snapshot(project: FakeProject) -> Json:
    folders = project.pool.root.walk()[1:]
    clips = [c for f in folders for c in f.clips]
    return {
        "bins_created": [f.path for f in folders if not f.preexisting],
        "clips_per_bin": {f.path: [c.path for c in f.clips] for f in folders if f.clips},
        "imported": [c.path for c in clips if not c.preexisting],
        "audio_sync": project.pool.sync_calls,
        "timelines": [_timeline(t) for t in project.timelines if not t.preexisting],
        "render_jobs": list(project.render_jobs.values()),
        "proxy_links": {c.path: c.proxy for c in clips if c.proxy},
    }


def _timeline(timeline: FakeTimeline) -> Json:
    return {
        "name": timeline.name,
        "bin": timeline.bin_path,
        "start_timecode": timeline.start_timecode,
        "tracks": {
            kind: [{"name": t.name, "items": [_item(i) for i in t.items]} for t in tracks]
            for kind, tracks in timeline.tracks.items()
        },
        "links": [[i.clip.path for i in group] for group in timeline.links],
    }


def _item(item: FakeTimelineItem) -> Json:
    return {
        "clip": item.clip.path,
        "recordFrame": item.record,
        "startFrame": item.start,
        "endFrame": item.end,
        "mediaType": item.media_type,
    }
