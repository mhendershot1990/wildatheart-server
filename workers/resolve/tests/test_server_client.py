"""The server side of the worker: JobDetail → job spec, preset cache, the HTTP client, CLI."""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

from tests.fake_server import ROOT, STEPS, FakeServer, job_detail, steps_with
from wah_resolve import worker_cli
from wah_resolve.presets import PresetCache, job_presets, remember_imports
from wah_resolve.server import HttpServer, ServerError
from wah_resolve.server_job import clip_path, to_spec
from wah_resolve.spec import SpecError

type Json = dict[str, Any]


def test_job_detail_becomes_a_spec() -> None:
    job = to_spec(job_detail())
    assert job.id == "job-1"
    assert job.project_root == ROOT
    assert job.resolve_project.db_type == "Disk"
    assert [c.id for c in job.clips] == ["a1", "b1"]
    assert job.clips[0].path == f"{ROOT}/01_ORIGINALS/VIDEO/03/A/A001/A001C001.mov"
    assert job.audio_clips[0].recorder == "MixPre"
    assert [s.type for s in job.steps] == [s["type"] for s in STEPS]
    assert job.steps[3].options == {
        "name_template": "D03_2026-12-10",
        "bin_template": "Timelines/D03",
    }
    render = job.steps[4].options
    assert (render["output"], render["clips"], render["link_as_proxy"]) == (
        "clip",
        ["a1", "b1"],
        True,
    )


def test_items_say_which_steps_use_them() -> None:
    detail = job_detail()
    for item in detail["items"]:
        item["steps"] = [4] if item["uuid"] == "a1" else []
    job = to_spec(detail)
    assert job.steps[4].options["clips"] == ["a1"]
    assert [audio.sync for audio in job.audio_clips] == [False]


def test_filled_names_keep_their_braces() -> None:
    job = to_spec(job_detail(steps=steps_with(3, name="D03_{odd}")))
    assert job.steps[3].options["name_template"] == "D03_{{odd}}"


def test_cloud_project_reference() -> None:
    ref = {"key": "c", "kind": "cloud", "project_name": "CAP Cloud", "create_if_missing": True}
    ref |= {"cloud_media_path": "/Volumes/LL/CAP", "cloud_sync_mode": "none"}
    job = to_spec(job_detail(resolve_project=ref))
    assert job.resolve_project.kind == "cloud"
    assert job.resolve_project.cloud_media_path == "/Volumes/LL/CAP"


def test_image_sequence_is_its_folder() -> None:
    frames = [f"/root/A/C001/C001.{n:07}.exr" for n in range(3)]
    assert clip_path(frames) == "/root/A/C001"
    assert clip_path(["/root/A/one.mov"]) == "/root/A/one.mov"
    with pytest.raises(SpecError):
        clip_path(["/root/A/x.exr", "/root/B/y.exr"])
    with pytest.raises(SpecError, match="doesn't mount"):
        clip_path([None])


def test_missing_mount_is_a_spec_error() -> None:
    with pytest.raises(SpecError, match="doesn't mount"):
        to_spec(job_detail(project_folder=None))


def _preset_detail(sha: str) -> Json:
    return job_detail(steps=steps_with(4, preset_file_sha256=sha))


def test_preset_file_downloaded_once_and_reimported_when_changed(tmp_path: Path) -> None:
    server = FakeServer(preset_files={"p-uuid": b"<xml/>"})
    cache = PresetCache(tmp_path)
    v1 = hashlib.sha256(b"<xml/>").hexdigest()
    first = job_presets(_preset_detail(v1), server, cache)["proxy"]
    assert first["force_import"] is True
    assert Path(first["preset_file"]).read_bytes() == b"<xml/>"
    remember_imports(_preset_detail(v1), cache, {4})
    again = job_presets(_preset_detail(v1), server, cache)["proxy"]
    assert again["force_import"] is False
    assert len(server.named("preset_file")) == 1
    server.preset_files["p-uuid"] = b"<xml v2/>"
    v2 = hashlib.sha256(b"<xml v2/>").hexdigest()
    changed = job_presets(_preset_detail(v2), server, cache)["proxy"]
    assert changed["force_import"] is True
    assert len(server.named("preset_file")) == 2


class _Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list[Json]] = []

    def _answer(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        _Handler.seen.append(
            {"method": self.command, "path": self.path, "body": body}
            | {"auth": self.headers["Authorization"], "station": self.headers["X-WAH-Workstation"]}
        )
        if self.path.endswith("/claim"):
            self.send_response(204)
            self.end_headers()
            return
        if self.path.endswith("/heartbeat"):
            error = {"error": {"code": "job_canceled", "message": "stop"}}
            self._json(409, error)
            return
        self._json(200, {"status": "running"})

    def _json(self, status: int, data: Json) -> None:
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:
        self._answer()

    def do_PATCH(self) -> None:
        self._answer()

    def log_message(self, format: str, *args: Any) -> None:
        return


@pytest.fixture
def http_server() -> Iterator[HttpServer]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    _Handler.seen.clear()
    yield HttpServer(f"http://127.0.0.1:{httpd.server_port}", "wah_k_test", "ws-uuid")
    httpd.shutdown()


def test_http_client_sends_key_and_workstation(http_server: HttpServer) -> None:
    assert http_server.claim({"worker_kind": "headless"}) is None
    assert http_server.report_item("j", "i", {"progress": 0.5}) == {"status": "running"}
    first, second = _Handler.seen
    assert first["path"] == "/api/v1/resolve-jobs/claim"
    assert first["auth"] == "Bearer wah_k_test"
    assert first["station"] == "ws-uuid"
    assert second["method"] == "PATCH"
    assert second["body"] == {"progress": 0.5}


def test_http_client_raises_the_servers_error_code(http_server: HttpServer) -> None:
    with pytest.raises(ServerError) as caught:
        http_server.heartbeat("j")
    assert (caught.value.status, caught.value.code) == (409, "job_canceled")


def test_unreachable_server() -> None:
    client = HttpServer("http://127.0.0.1:9", "k", "w", timeout=2)
    with pytest.raises(ServerError) as caught:
        client.heartbeat("j")
    assert caught.value.code == "unreachable"


def test_cli_needs_its_environment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in worker_cli.REQUIRED:
        monkeypatch.delenv(name, raising=False)
    assert worker_cli.main(["--dry-run"]) == 2
    assert "WAH_API_KEY" in capsys.readouterr().err
