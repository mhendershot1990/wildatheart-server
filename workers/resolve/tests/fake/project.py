"""Fake project: timelines, render presets, render settings and the render queue."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.fake.media import FakeMediaPool
from tests.fake.recorder import Recorder
from tests.fake.timeline import FakeTimeline

# The keys Resolve's README lists under "Looking up Render Settings" (the ones we use).
RENDER_KEYS = {"SelectAllFrames", "MarkIn", "MarkOut", "TargetDir", "CustomName"}


class FakeProject:
    def __init__(self, name: str, rec: Recorder, timeline_rate: str = "24") -> None:
        self.name, self.rec, self.timeline_rate = name, rec, timeline_rate
        self.pool = FakeMediaPool(self, rec)
        self.timelines: list[FakeTimeline] = []
        self.current_timeline: FakeTimeline | None = None
        self.presets: set[str] = set()
        self.loaded_preset: str | None = None
        self.render_mode = 0
        self.render_settings: dict[str, Any] = {}
        self.render_jobs: dict[str, dict[str, Any]] = {}
        self.rendering_polls = 0

    def add_timeline(self, name: str, bin_path: str) -> FakeTimeline | None:
        if any(t.name == name for t in self.timelines):
            return None
        timeline = FakeTimeline(name, bin_path, self.timeline_rate, self.rec)
        self.timelines.append(timeline)
        self.current_timeline = timeline
        return timeline

    def GetName(self) -> str:
        return self.name

    def GetMediaPool(self) -> FakeMediaPool:
        return self.pool

    def GetSetting(self, settingName: str) -> Any:
        return self.timeline_rate if settingName == "timelineFrameRate" else ""

    def GetTimelineCount(self) -> int:
        return len(self.timelines)

    def GetTimelineByIndex(self, idx: int) -> FakeTimeline | None:
        return self.timelines[idx - 1] if 1 <= idx <= len(self.timelines) else None

    def SetCurrentTimeline(self, timeline: FakeTimeline) -> bool:
        self.current_timeline = timeline
        return True

    def LoadRenderPreset(self, presetName: str) -> bool:
        self.rec.call("Project.LoadRenderPreset", presetName)
        if presetName not in self.presets:
            return False
        self.loaded_preset = presetName
        return True

    def SetCurrentRenderMode(self, renderMode: int) -> bool:
        self.render_mode = renderMode
        return True

    def SetRenderSettings(self, settings: dict[Any, Any]) -> bool:
        if not set(settings) <= RENDER_KEYS:
            return False
        self.render_settings |= settings
        return True

    def AddRenderJob(self) -> str:
        if self.current_timeline is None or self.loaded_preset is None:
            return ""
        job_id = f"job-{len(self.render_jobs) + 1}"
        self.render_jobs[job_id] = {
            "timeline": self.current_timeline.name,
            "preset": self.loaded_preset,
            "mode": self.render_mode,
            **self.render_settings,
            "status": "Ready",
        }
        self.rec.call("Project.AddRenderJob", job_id)
        return job_id

    def StartRendering(self, jobIds: list[str]) -> bool:
        self.rec.call("Project.StartRendering", list(jobIds))
        for job_id in jobIds:
            job = self.render_jobs[job_id]
            out = Path(job["TargetDir"]) / f"{job['CustomName']}{self.rec.world.render_extension}"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"")
            job["status"] = "Complete"
        self.rendering_polls = 2
        return True

    def IsRenderingInProgress(self) -> bool:
        self.rendering_polls = max(0, self.rendering_polls - 1)
        return self.rendering_polls > 0

    def GetRenderJobStatus(self, jobId: str) -> dict[str, Any]:
        job = self.render_jobs.get(jobId, {"status": "Failed"})
        return {"JobStatus": job["status"], "CompletionPercentage": 100}

    def GetCurrentRenderFormatAndCodec(self) -> dict[str, str]:
        return {"format": self.rec.world.render_extension.lstrip("."), "codec": "fake"}

    def StopRendering(self) -> None:
        self.rec.call("Project.StopRendering")
