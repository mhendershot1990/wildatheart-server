"""Menu bar HTTP client, Keychain wrapper and LaunchAgent (no network, no real Keychain)."""

import io
import json
import subprocess
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from typing import Any

import pytest

from wah_server.menubar import client, install, keychain, main
from wah_server.menubar.client import ApiError, Client, UnreachableError, poll

HEALTH = {
    "status": "ok",
    "version": "0.1.0",
    "schema_revision": "abc",
    "db_ok": True,
    "last_backup_at": "2026-12-07T14:00:00+00:00",
    "last_backup_ok": True,
    "min_client_version": "0.1.0",
}
SUMMARY = {
    "started_at": "2026-12-06T12:00:00Z",
    "last_backup_error": None,
    "active_users": 3,
    "active_api_keys": 2,
    "workstations": 4,
}
KEY = "wah_0123abcd_secret-PART_x"


class FakeServer:
    """Replaces urlopen: answers by path, records requests."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request, **_: object) -> io.BytesIO:
        self.requests.append(request)
        path = request.full_url.removeprefix("http://wah.test")
        answer = self.answers[path]
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())


def _http_error(status: int, message: str) -> urllib.error.HTTPError:
    body = io.BytesIO(json.dumps({"error": {"message": message}}).encode())
    return urllib.error.HTTPError("http://wah.test", status, "err", Message(), body)


def _serve(monkeypatch: pytest.MonkeyPatch, answers: dict[str, Any]) -> FakeServer:
    server = FakeServer(answers)
    monkeypatch.setattr(urllib.request, "urlopen", server)
    return server


def test_poll_reads_health_and_summary_with_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    software = [{"package": "launcher", "version": "0.6.0"}]
    answers = {
        "/api/v1/health": HEALTH,
        "/api/v1/admin/summary": SUMMARY,
        "/api/v1/software": software,
    }
    server = _serve(monkeypatch, answers)
    result = poll(Client("http://wah.test", KEY))
    assert result.health is not None and result.health.db_ok
    assert result.summary is not None and result.summary.workstations == 4
    assert result.software == {"launcher": "0.6.0"}
    assert server.requests[1].get_header("Authorization") == f"Bearer {KEY}"


def test_poll_tolerates_a_server_without_software(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {
        "/api/v1/health": HEALTH,
        "/api/v1/admin/summary": SUMMARY,
        "/api/v1/software": _http_error(404, "Not Found"),
    }
    _serve(monkeypatch, answers)
    result = poll(Client("http://wah.test", KEY))
    assert result.summary is not None and result.software is None


def test_poll_without_key_skips_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _serve(monkeypatch, {"/api/v1/health": HEALTH})
    result = poll(Client("http://wah.test"))
    assert result.summary is None and result.problem is not None
    assert server.requests[0].get_header("Authorization") is None


def test_poll_treats_bad_gateway_as_down(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, {"/api/v1/health": _http_error(502, "Bad Gateway")})
    assert poll(Client("http://wah.test", KEY)).health is None


def test_poll_reports_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = urllib.error.URLError(ConnectionRefusedError("refused"))
    _serve(monkeypatch, {"/api/v1/health": refused})
    result = poll(Client("http://wah.test", KEY))
    assert result.health is None and "unreachable" in (result.problem or "")


def test_start_backup_surfaces_the_server_message(monkeypatch: pytest.MonkeyPatch) -> None:
    busy = _http_error(409, "A backup is already running.")
    _serve(monkeypatch, {"/api/v1/admin/backups": busy})
    with pytest.raises(ApiError, match="already running") as caught:
        Client("http://wah.test", KEY).start_backup()
    assert caught.value.status == 409


def test_timeout_is_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, {"/api/v1/health": TimeoutError("timed out")})
    with pytest.raises(UnreachableError):
        Client("http://wah.test").health()


def test_key_is_not_in_repr_and_url_is_configurable(monkeypatch: pytest.MonkeyPatch) -> None:
    assert KEY not in repr(Client("http://wah.test", KEY))
    monkeypatch.setenv("WAH_MENUBAR_URL", "https://example.test/")
    assert client.server_url() == "https://example.test"


def test_store_api_key_sends_it_on_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[list[str], str | None]] = []

    def fake_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append((args, kwargs.get("input")))
        return subprocess.CompletedProcess(args, 0, stdout=KEY + "\n")

    monkeypatch.setattr(subprocess, "run", fake_run)
    keychain.store_api_key(KEY)
    store_args, store_input = calls[0]
    assert KEY not in " ".join(store_args)
    assert store_input is not None and f"-w {KEY}" in store_input
    assert keychain.read_api_key() == KEY


def test_store_api_key_rejects_non_keys() -> None:
    with pytest.raises(ValueError, match="wah API key"):
        keychain.store_api_key("hunter2; rm -rf /")


def test_launch_agent_starts_at_login_only() -> None:
    agent = install.launch_agent(Path("/opt/wah/bin/wah-menubar"), {})
    assert agent["Label"] == "com.wildatheart.wah-menubar"
    assert agent["ProgramArguments"] == ["/opt/wah/bin/wah-menubar"]
    assert (agent["RunAtLoad"], agent["KeepAlive"]) == (True, False)
    assert "EnvironmentVariables" not in agent
    env = {"WAH_MENUBAR_URL": "https://x.test"}
    assert install.launch_agent(Path("/x"), env)["EnvironmentVariables"] == env


def test_install_rejects_a_bad_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(install.getpass, "getpass", lambda _prompt: "not-a-key")
    assert main(["install"]) == 1
