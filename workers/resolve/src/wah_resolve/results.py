"""What steps report back: per-item results and flags, per-step and per-job status."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from wah_resolve.api import MediaPoolItem, Project, Timeline

NO_TIMECODE = "no_timecode"
NO_AUDIO_MATCH = "no_audio_match"
type ItemStatus = Literal["ok", "skipped", "failed"]


class StepError(RuntimeError):
    """A step can't continue; the job stops here."""


@dataclass
class ItemResult:
    id: str
    status: ItemStatus = "ok"
    flags: list[str] = field(default_factory=lambda: [])
    detail: str = ""
    output: str | None = None


@dataclass
class StepResult:
    step: str
    ok: bool = True
    items: list[ItemResult] = field(default_factory=lambda: [])
    info: dict[str, Any] = field(default_factory=lambda: {})
    error: str = ""

    def item(self, item_id: str) -> ItemResult:
        """The result row for an item, created on first use."""
        for existing in self.items:
            if existing.id == item_id:
                return existing
        created = ItemResult(item_id)
        self.items.append(created)
        return created

    def fail_item(self, item_id: str, detail: str) -> None:
        row = self.item(item_id)
        row.status, row.detail = "failed", detail


@dataclass
class JobResult:
    job_id: str
    steps: list[StepResult] = field(default_factory=lambda: [])

    @property
    def status(self) -> str:
        if any(not s.ok for s in self.steps):
            return "failed"
        failed = any(i.status == "failed" for s in self.steps for i in s.items)
        return "completed_with_errors" if failed else "completed"

    def to_json(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "status": self.status,
            "steps": [asdict(s) for s in self.steps],
        }


@dataclass
class JobState:
    """What earlier steps hand to later ones within one job run."""

    project: Project | None = None
    media: dict[str, MediaPoolItem] = field(default_factory=lambda: {})
    timeline: Timeline | None = None
    timeline_name: str | None = None
