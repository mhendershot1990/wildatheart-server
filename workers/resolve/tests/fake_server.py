"""An in-memory wah-server for the job loop: queued jobs in, every report recorded.

Job details follow the server's JobDetail (dev-docs/04 Resolve jobs); `job_detail` builds one
for conformance case 01's day (two cameras, one recorder) with a per-clip proxy render.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from wah_resolve.server import ServerError

type Json = dict[str, Any]
ROOT = "/nas/CAP"
CLIPS = [  # uuid, role, roll, camera/recorder, bin, file, tc, frames
    (
        "a1",
        "video",
        "A001",
        "A",
        "01_ORIGINALS/VIDEO/03/A/A001",
        "A001C001.mov",
        "10:00:00:00",
        250,
    ),
    (
        "b1",
        "video",
        "B001",
        "B",
        "01_ORIGINALS/VIDEO/03/B/B001",
        "B001C001.mov",
        "10:00:05:00",
        250,
    ),
    ("s1", "audio", "SND01", "MixPre", "01_ORIGINALS/AUDIO/03", "REC01.wav", "09:59:50:00", 3000),
]
STEPS: list[Json] = [
    {"type": "open_project", "options": {"resolve_project": "edit"}},
    {"type": "import", "options": {}},
    {
        "type": "sync_audio",
        "options": {
            "match": {"asset_type": "audio_original"},
            "mode": "timecode",
            "channel": "auto",
        }
        | {"audio_from": "selection", "audio_sources": "primary", "primary_recorder": "MixPre"},
    },
    {"type": "build_timeline", "options": {"name": "D03_2026-12-10", "bin": "Timelines/D03"}},
    {
        "type": "render",
        "options": {"preset": "proxy", "per": "clip", "preset_uuid": "p-uuid"}
        | {"resolve_preset_name": "WAH Proxy", "preset_file_sha256": None}
        | {"asset_type": "proxy", "path_template": "proxy", "link_as_proxy": True},
    },
]


def steps_with(index: int, **options: Any) -> list[Json]:
    """A copy of STEPS with some of one step's options changed."""
    steps = copy.deepcopy(STEPS)
    steps[index]["options"] |= options
    return steps


def item(spec: tuple[str, str, str, str, str, str, str, int]) -> Json:
    uuid, role, roll, label, bin_path, name, tc, frames = spec
    return {
        "uuid": uuid,
        "role": role,
        "roll": roll,
        "camera": label if role == "video" else "SND",
        "recorder": label if role == "audio" else None,
        "start_tc": tc,
        "fps": "25",
        "duration_frames": frames,
        "bin": bin_path,
        "steps": [4] if role == "video" else [2],
        "files": [f"{ROOT}/{bin_path}/{name}"],
        "status": "queued",
    }


def job_detail(uuid: str = "job-1", steps: list[Json] | None = None, **changes: Any) -> Json:
    detail: Json = {
        "uuid": uuid,
        "project_code": "CAP",
        "session": "D03",
        "day_number": 3,
        "day_date": "2026-12-10",
        "workflow_label": "Ingest day",
        "project_folder": ROOT,
        "audio_sources": "primary",
        "primary_recorder": "MixPre",
        "resolve_project": {
            "key": "edit",
            "kind": "local",
            "project_name": "CAP_Edit",
            "create_if_missing": False,
            "db_type": "disk",
            "db_name": "Local Database",
            "db_ip": None,
            "folder_path": "Podcasts/CAP",
        },
        "steps": [{"index": i, "status": "pending", **s} for i, s in enumerate(steps or STEPS)],
        "items": [item(c) for c in CLIPS],
    }
    return copy.deepcopy(detail | changes)


@dataclass
class FakeServer:
    out_dir: str = "out"
    queue: list[Json] = field(default_factory=lambda: [])
    calls: list[tuple[str, Any]] = field(default_factory=lambda: [])
    canceled: set[str] = field(default_factory=set[str])
    preset_files: dict[str, bytes] = field(default_factory=lambda: {})
    refuse_steps_after: int | None = None  # report_step answers job_canceled after this many

    def claim(self, body: Json) -> Json | None:
        self.calls.append(("claim", body))
        return self.queue.pop(0) if self.queue else None

    def heartbeat(self, job: str) -> Json:
        self.calls.append(("heartbeat", job))
        self._check(job)
        return {"status": "running"}

    def report_step(self, job: str, index: int, body: Json) -> Json:
        self.calls.append(("step", (index, body)))
        steps = [c for c in self.calls if c[0] == "step"]
        if self.refuse_steps_after is not None and len(steps) > self.refuse_steps_after:
            self.canceled.add(job)
        self._check(job)
        return {"status": "running"}

    def report_item(self, job: str, item: str, body: Json) -> Json:
        self.calls.append(("item", (item, body)))
        self._check(job)
        return {"uuid": item}

    def request_output(self, job: str, body: Json) -> Json:
        self.calls.append(("output", body))
        stem = body.get("item") or "day"
        return {
            "asset_uuid": f"asset-{stem}",
            "absolute_path": f"{self.out_dir}/{stem}.{body['ext']}",
        }

    def complete(self, job: str, body: Json) -> Json:
        self.calls.append(("complete", body))
        self._check(job)
        return {"status": "failed" if body.get("error") else "completed"}

    def preset_file(self, preset: str) -> bytes:
        self.calls.append(("preset_file", preset))
        return self.preset_files[preset]

    def _check(self, job: str) -> None:
        if job in self.canceled:
            raise ServerError(409, "job_canceled", "The job was canceled; stop working on it.")

    def named(self, name: str) -> list[Any]:
        return [args for call, args in self.calls if call == name]
