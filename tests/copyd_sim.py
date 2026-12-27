"""Plays wah-copyd's part in tests: spool events and a wah-transfer-log/1, built from the plan."""

import hashlib
import uuid as uuidlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from tests.offload_helpers import RED_CARD, Setup

JOB = "JOB-1"


def digest(path: str) -> str:
    return hashlib.sha256(path.encode()).hexdigest()[:16]


@dataclass
class Copyd:
    client: TestClient
    setup: Setup
    offload: dict
    headers: dict[str, str] = field(default_factory=dict)
    job: str = JOB
    number: int = 0  # which of the offload's copy jobs

    def __post_init__(self) -> None:
        self.copy_job = self.offload["jobs"][self.number]
        self.headers = self.headers or self.setup.assistant
        self.ids = {d["label"]: f"D-{i}" for i, d in enumerate(self.copy_job["destinations"])}

    def destinations(self, status: str = "pending", **overrides: str) -> list[dict]:
        return [
            {
                "id": self.ids[d["label"]],
                "rootPath": d["absolute_destination_path"],
                "status": overrides.get(d["label"], status),
            }
            for d in self.copy_job["destinations"]
        ]

    def event(
        self, kind: str, minutes_ago: int = 0, spool_id: str | None = None, **payload: object
    ) -> str:
        body = {
            "spool_id": spool_id or str(uuidlib.uuid4()),
            "type": kind,
            "occurred_at": (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat(),
            "source": "wah-copyd/0.1.0",
            "payload": {"jobId": self.job, "externalRef": self.copy_job["uuid"], **payload},
        }
        response = self.client.post("/hooks/transfer/events", json=body, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()["result"]

    def accept_and_run(self) -> None:
        assert (
            self.event("job.accepted", mode="offload", destinations=self.destinations())
            == "processed"
        )
        assert self.event("job.state", state="running") == "processed"

    def plan(self) -> dict[str, dict]:
        url = f"/api/v1/copy-jobs/{self.copy_job['uuid']}/plan"
        lines = self.client.get(url, headers=self.headers).json()["lines"]
        return {line["path"]: line for line in lines}

    def log_lines(
        self,
        *,
        failed_labels: tuple[str, ...] = (),
        state: str = "completed",
        skip: tuple[str, ...] = (),
        extra: tuple[str, ...] = (),
        size_of: dict | None = None,
    ) -> list[dict]:
        """Header, a line per planned file, summary - as wah-copyd's TransferLogWriter writes."""
        statuses = {
            label: "failed" if label in failed_labels else "completed" for label in self.ids
        }
        header = {
            "schema": "wah-transfer-log/1",
            "jobId": self.job,
            "mode": "offload",
            "state": state,
            "finishedAt": datetime.now(UTC).isoformat(),  # a new value for every run of JOB
            "destinations": self.destinations(**statuses),
        }
        plan = self.plan()
        planned = [p for p, line in plan.items() if line["action"] == "copy" and p not in skip]
        lines = [header]
        for path in [*planned, *extra]:
            targets = plan.get(path, {}).get("targets", {})
            size = (size_of or {}).get(path, self._size(path))
            lines.append(self._file_line(path, targets, size, failed_labels))
        lines.append({"summary": {"files": len(lines) - 1}})
        return lines

    def _file_line(
        self, path: str, targets: dict[str, str], size: int, failed: tuple[str, ...]
    ) -> dict:
        verified = {"state": "verified", "xxh64": digest(path)}
        if self.copy_job["copyd_options"]["verifyMode"] == "none":
            verified = {"state": "written"}
        dests = {}
        for d in self.copy_job["destinations"]:
            root = d["absolute_destination_path"]
            if targets and root not in targets:
                continue
            result = {"state": "failed"} if d["label"] in failed else verified
            target = targets.get(root, f"Footage/{path}")
            dests[self.ids[d["label"]]] = {**result, "target": target}
        return {
            "path": path,
            "size": size,
            "state": "done",
            "attempt": 0,
            "source": {"xxh64": digest(path)},
            "destinations": dests,
        }

    def upload_log(self, lines: list[dict], per_page: int = 3) -> list[str]:
        url = f"/api/v1/copy-jobs/{self.copy_job['uuid']}/transfer-log"
        results = []
        for number, start in enumerate(range(0, len(lines), per_page), start=1):
            body = {"job_id": self.job, "page": number, "lines": lines[start : start + per_page]}
            response = self.client.post(url, json=body, headers=self.headers)
            assert response.status_code == 200, response.text
            results.append(response.json()["result"])
        return results

    def _size(self, path: str) -> int:
        return dict(RED_CARD).get(path, 7)

    def state(self) -> dict:
        return self.client.get(
            f"/api/v1/offloads/{self.offload['uuid']}", headers=self.headers
        ).json()

    def roll(self) -> dict:
        url = f"/api/v1/rolls/{self.offload['roll_uuid']}"
        return self.client.get(url, headers=self.setup.producer).json()
