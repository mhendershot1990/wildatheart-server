"""GET /api/v1/events over a real HTTP server: a client sees a real change, replays after a
reconnect, and is cut off once its session ends."""

import socket
import threading
import time
from collections.abc import Iterator

import httpx2
import pytest
import uvicorn

from tests.conftest import PASSWORD, make_user
from wah_server.app import create_app
from wah_server.models import Role
from wah_server.services import event_stream

H = dict[str, str]


@pytest.fixture
def server() -> Iterator[str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(
        create_app(), host="127.0.0.1", port=port, log_level="warning", timeout_graceful_shutdown=1
    )
    running = uvicorn.Server(config)
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not running.started and time.monotonic() < deadline:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    running.should_exit = True
    thread.join(10)


@pytest.fixture
def http(server: str) -> Iterator[httpx2.Client]:
    with httpx2.Client(base_url=server, timeout=10) as client:
        yield client


def sign_in(http: httpx2.Client) -> H:
    make_user("pat", Role.PRODUCER)
    body = {"username": "pat", "password": PASSWORD}
    token = http.post("/api/v1/auth/login", json=body).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def next_event(lines: Iterator[str]) -> dict[str, str]:
    """The next `event:` block's fields, skipping comments and retry lines."""
    fields: dict[str, str] = {}
    for line in lines:
        if not line:
            if "event" in fields:
                return fields
            continue
        name, _, value = line.partition(":")
        if name in {"event", "id", "data"}:
            fields[name] = value.strip()
    raise AssertionError(f"stream ended; got {fields}")


def rename(http: httpx2.Client, headers: H, project: dict, version: int) -> None:
    url = f"/api/v1/projects/{project['uuid']}"
    body = {"name": f"Renamed {version}"}
    response = http.patch(url, json=body, headers={**headers, "If-Match": str(version)})
    assert response.status_code == 200, response.text


def test_a_client_receives_a_real_change_and_replays_after_reconnect(http: httpx2.Client) -> None:
    headers = sign_in(http)
    project = http.post("/api/v1/projects", json={"code": "SSE-1", "name": "S"}, headers=headers)
    project = project.json()
    with http.stream("GET", "/api/v1/events", headers=headers) as stream:
        assert stream.headers["content-type"].startswith("text/event-stream")
        lines = stream.iter_lines()
        assert next(lines) == ": connected", "subscribed before any change is made"
        rename(http, headers, project, 1)
        first = next_event(lines)
    assert first["event"] == "project.updated"
    assert project["uuid"] in first["data"]

    rename(http, headers, project, 2)  # while disconnected
    replay = {**headers, "Last-Event-ID": first["id"]}
    with http.stream("GET", "/api/v1/events", headers=replay) as stream:
        missed = next_event(stream.iter_lines())
    assert missed["event"] == "project.updated"
    assert missed["id"] != first["id"]


def test_the_stream_ends_when_the_session_does(
    http: httpx2.Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(event_stream, "RECHECK_S", 0.2)
    headers = sign_in(http)
    with http.stream("GET", "/api/v1/events", headers=headers) as stream:
        lines = stream.iter_lines()
        assert next(lines) == ": connected"
        assert http.post("/api/v1/auth/logout", headers=headers).status_code in {200, 204}
        rest = list(lines)  # returns once the server closes the stream
    assert not any(line.startswith("event:") for line in rest)
    assert http.get("/api/v1/events", headers=headers).status_code == 401
