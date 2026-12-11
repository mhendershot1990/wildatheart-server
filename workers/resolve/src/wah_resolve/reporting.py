"""Report a job's progress to the server: each step, and each item's flags, outputs, failures."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from wah_resolve.results import ItemResult, StepResult
from wah_resolve.server import Json, Server
from wah_resolve.steps.render import DAY

MAX_TEXT = 2000  # the server's limit on messages and errors


@dataclass
class Reporter:
    server: Server
    job: str
    items: list[str]  # every item uuid of the job
    steps: int
    failed: set[str] = field(default_factory=set[str])

    def started(self, index: int) -> None:
        self.server.report_step(self.job, index, {"status": "running"})

    def finished(
        self, index: int, result: StepResult, outputs: dict[str, list[Json]] | None = None
    ) -> None:
        """Items first (their flags, outputs, failures), then the step's own status."""
        outputs = outputs or {}
        rows = {row.id: row for row in result.items}
        progress = (index + 1) / self.steps
        for item in [i for i in self.items if i in rows or i in outputs]:
            self.server.report_item(
                self.job, item, self._item(item, rows.get(item), outputs.get(item, []), progress)
            )
        body: dict[str, Any] = {"status": "completed" if result.ok else "failed"}
        body["message"] = _text(result.error or _summary(result))
        body["outputs"] = outputs.get(DAY, [])
        self.server.report_step(self.job, index, body)

    def skipped(self, index: int, message: str) -> None:
        self.server.report_step(self.job, index, {"status": "skipped", "message": _text(message)})

    def close_items(self, status: str) -> None:
        """At the end of a job: every item that didn't fail is `status` (completed/skipped)."""
        for item in self.items:
            if item not in self.failed:
                self.server.report_item(self.job, item, {"status": status, "progress": 1.0})

    def _item(
        self, item: str, row: ItemResult | None, outputs: list[Json], progress: float
    ) -> Json:
        body: dict[str, Any] = {"progress": progress}
        if outputs:
            body["outputs"] = outputs
        if row is None:
            return body
        body["flags"] = sorted(set(row.flags))
        if row.status == "failed":
            body |= {"status": "failed", "error": _text(row.detail or "failed")}
            self.failed.add(item)
        return body


def _summary(result: StepResult) -> str:
    counts: dict[str, int] = {}
    for row in result.items:
        counts[row.status] = counts.get(row.status, 0) + 1
    parts = [f"{n} {status}" for status, n in sorted(counts.items())]
    return ", ".join(parts) or "done"


def _text(message: str) -> str:
    return message[:MAX_TEXT]
