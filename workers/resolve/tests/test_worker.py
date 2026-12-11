"""The job loop against a fake server and a fake Resolve: claim → steps → reports → complete."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from tests.fake import FakeResolve, build_fake
from tests.fake_server import CLIPS, ROOT, FakeServer, job_detail, steps_with
from wah_resolve.presets import PresetCache
from wah_resolve.server import ServerError
from wah_resolve.session import ResolveSession, ResolveUnavailableError
from wah_resolve.worker import Worker, WorkerConfig, run_forever, work_once

type Json = dict[str, Any]


def resolve_state(**changes: Any) -> Json:
    project: Json = {"folder": "Podcasts/CAP", "name": "CAP_Edit", "timeline_rate": "25"}
    project["render_presets"] = ["WAH Proxy"]
    frames = {f"{ROOT}/{c[4]}/{c[5]}": c[7] for c in CLIPS}
    return {"projects": [project], "media_frames": frames} | changes


def make_worker(
    server: FakeServer, tmp_path: Path, fake: FakeResolve | None = None, **config: Any
) -> Worker:
    resolve = fake or build_fake(resolve_state())
    settings: dict[str, Any] = {
        "heartbeat_seconds": 60.0,
        "preset_cache": PresetCache(tmp_path / "presets"),
    }
    return Worker(
        server,
        lambda: ResolveSession(resolve, sleep=lambda _s: None),
        WorkerConfig(**(settings | config)),
        sleep=lambda _s: None,
    )


@pytest.fixture
def server(tmp_path: Path) -> FakeServer:
    return FakeServer(out_dir=str(tmp_path / "proxies"))


def test_runs_a_claimed_job_and_reports_everything(server: FakeServer, tmp_path: Path) -> None:
    server.queue.append(job_detail())
    assert work_once(make_worker(server, tmp_path))
    claim = server.named("claim")[0]
    assert claim == {
        "worker_kind": "headless",
        "cloud_ready": False,
        "resolve_version": "20.2.0.fake",
    }
    statuses = [(i, body["status"]) for i, body in server.named("step")]
    assert statuses == [(i, s) for i in range(5) for s in ("running", "completed")]
    assert server.named("complete") == [{"error": None}]


def test_render_outputs_come_from_the_server_and_are_reported(
    server: FakeServer, tmp_path: Path
) -> None:
    server.queue.append(job_detail())
    work_once(make_worker(server, tmp_path))
    assert server.named("output") == [
        {"step": 4, "item": "a1", "ext": "mov"},
        {"step": 4, "item": "b1", "ext": "mov"},
    ]
    reports = {item: body for item, body in server.named("item") if "outputs" in body}
    assert reports["a1"]["outputs"] == [
        {"asset": "asset-a1", "step": 4, "failed": False}
        | {"size_bytes": 0, "linked_in_resolve": True}
    ]
    assert (tmp_path / "proxies" / "b1.mov").exists()


def test_items_get_flags_then_complete(server: FakeServer, tmp_path: Path) -> None:
    detail = job_detail()
    detail["items"][1]["start_tc"] = None  # B camera without timecode
    server.queue.append(detail)
    work_once(make_worker(server, tmp_path))
    flags = {item: body.get("flags") for item, body in server.named("item") if body.get("flags")}
    assert flags["b1"] == ["no_timecode"]
    closing = [item for item, body in server.named("item") if body.get("status") == "completed"]
    assert closing == ["a1", "b1", "s1"]


def test_a_stopping_step_fails_the_job(server: FakeServer, tmp_path: Path) -> None:
    detail = job_detail()
    detail["resolve_project"]["project_name"] = "Missing"
    server.queue.append(detail)
    work_once(make_worker(server, tmp_path))
    assert server.named("step")[-1][1]["status"] == "failed"
    error = server.named("complete")[0]["error"]
    assert error.startswith("step 0 open_project: project 'Missing' not found")


def test_unmounted_project_fails_the_job(server: FakeServer, tmp_path: Path) -> None:
    server.queue.append(job_detail(project_folder=None))
    work_once(make_worker(server, tmp_path))
    assert "doesn't mount" in server.named("complete")[0]["error"]


def test_dry_run_plans_without_resolve(server: FakeServer, tmp_path: Path) -> None:
    def no_resolve() -> ResolveSession:
        raise AssertionError("a dry run never connects")

    server.queue.append(job_detail())
    worker = Worker(server, no_resolve, WorkerConfig(dry_run=True), sleep=lambda _s: None)
    assert work_once(worker)
    assert server.named("claim")[0]["resolve_version"] == "dry-run"
    steps = server.named("step")
    assert [body["status"] for _, body in steps] == ["skipped"] * 5
    assert "local project 'CAP_Edit'" in steps[0][1]["message"]
    assert "a1 -> (path from the server) + LinkProxyMedia" in steps[4][1]["message"]
    assert [body["status"] for _, body in server.named("item")] == ["skipped"] * 3
    assert server.named("output") == []
    assert server.named("complete") == [{"error": None}]


def test_cancel_stops_at_the_next_report(server: FakeServer, tmp_path: Path) -> None:
    server.refuse_steps_after = 3  # canceled while import runs
    server.queue.append(job_detail())
    fake = build_fake(resolve_state())
    work_once(make_worker(server, tmp_path, fake))
    assert server.named("complete") == []
    assert len(server.named("step")) == 4
    assert "Project.AddRenderJob" not in fake.rec.names()


def test_cancel_seen_by_heartbeat_stops_before_the_next_step(
    server: FakeServer, tmp_path: Path
) -> None:
    def canceled(job: str) -> Json:
        raise ServerError(409, "job_canceled", "canceled")

    original = server.report_step

    def slow_step(job: str, index: int, body: Json) -> Json:
        if body["status"] == "completed":
            time.sleep(0.05)  # long enough for a heartbeat
        return original(job, index, body)

    server.heartbeat = canceled  # type: ignore[method-assign]
    server.report_step = slow_step  # type: ignore[method-assign]
    server.queue.append(job_detail())
    work_once(make_worker(server, tmp_path, heartbeat_seconds=0.001))
    assert [body["status"] for _, body in server.named("step")] == ["running", "completed"]
    assert server.named("complete") == []


def test_cloud_ready_is_sent_with_the_claim(server: FakeServer, tmp_path: Path) -> None:
    assert not work_once(make_worker(server, tmp_path, cloud_ready=True))
    assert server.named("claim")[0]["cloud_ready"] is True


def test_no_resolve_means_no_claim(server: FakeServer, tmp_path: Path) -> None:
    def unreachable() -> ResolveSession:
        raise ResolveUnavailableError("Resolve isn't running")

    server.queue.append(job_detail())
    worker = Worker(server, unreachable, WorkerConfig(), sleep=lambda _s: None)
    assert not work_once(worker)
    assert server.named("claim") == []


def test_run_forever_polls_until_max_jobs(server: FakeServer, tmp_path: Path) -> None:
    slept: list[float] = []
    worker = make_worker(server, tmp_path, poll_seconds=7.0)
    worker = Worker(worker.server, worker.connect, worker.config, sleep=slept.append)

    def claim_later(body: Json) -> Json | None:
        server.calls.append(("claim", body))
        return job_detail() if len(slept) == 2 else None

    server.claim = claim_later  # type: ignore[method-assign]
    assert run_forever(worker, max_jobs=1) == 1
    assert slept == [7.0, 7.0]


def test_per_timeline_render_reports_its_output_on_the_step(
    server: FakeServer, tmp_path: Path
) -> None:
    steps = steps_with(4, per="timeline")
    server.queue.append(job_detail(steps=steps))
    work_once(make_worker(server, tmp_path))
    assert server.named("output") == [{"step": 4, "ext": "mov"}]
    last = server.named("step")[-1][1]
    assert last["status"] == "completed"
    assert last["outputs"][0]["asset"] == "asset-day"


def test_image_sequence_imports_once_then_is_reused(server: FakeServer, tmp_path: Path) -> None:
    folder = f"{ROOT}/01_ORIGINALS/VIDEO/03/A/A001/C003C002"
    frames = [f"01_ORIGINALS/VIDEO/03/A/A001/C003C002/C003C002.{n:08}.exr" for n in range(3)]
    fake = build_fake(resolve_state())
    fake.rec.world.sequences[folder] = f"{folder}/C003C002.[00000000-00000002].exr"
    fake.rec.world.frames[folder] = 3
    for uuid in ("job-1", "job-2"):
        detail = job_detail(uuid, steps=steps_with(4)[:2])
        detail["items"][0]["files"] = frames
        server.queue.append(detail)
        work_once(make_worker(server, tmp_path, fake))
    imports = [args for name, args in fake.rec.calls if name == "MediaPool.ImportMedia"]
    assert [folder in paths for _, paths in imports].count(True) == 1
    assert server.named("complete") == [{"error": None}, {"error": None}]
