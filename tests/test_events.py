"""Live events: staged in a write, published on commit, filtered and replayed (dev-docs/04)."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.copyd_sim import Copyd
from tests.offload_helpers import Setup, make_setup, register
from wah_server.auth.principal import Actor, Principal
from wah_server.db.engine import transaction
from wah_server.models import Role
from wah_server.services import events
from wah_server.services.event_stream import may_see

H = dict[str, str]


@contextmanager
def captured() -> Iterator[list[events.Event]]:
    """Events published inside the block, as an open stream would receive them."""
    loop = asyncio.new_event_loop()
    subscriber, _ = events.subscribe(loop, None)
    got: list[events.Event] = []
    try:
        yield got
    finally:
        loop.run_until_complete(asyncio.sleep(0))
        while not subscriber.queue.empty():
            got.append(subscriber.queue.get_nowait())
        events.unsubscribe(subscriber)
        loop.close()


def types(got: list[events.Event]) -> list[str]:
    return [e.type for e in got]


def test_events_wait_for_commit_and_vanish_on_rollback() -> None:
    with captured() as got:
        with transaction(write=True) as db:
            events.stage(db, "project.updated", {"uuid": "p1", "status": "active"})
            events.stage(db, "project.updated", {"uuid": "p1", "status": "archived"})
            assert got == []
        with pytest.raises(RuntimeError), transaction(write=True) as db:
            events.stage(db, "project.updated", {"uuid": "p2"})
            raise RuntimeError
    assert [e.data for e in got] == [{"uuid": "p1", "status": "archived"}], "last one wins"


def test_replay_after_last_event_id() -> None:
    first = events.publish("project.updated", {"uuid": "a"})
    second = events.publish("project.updated", {"uuid": "b"})
    subscriber, backlog = events.subscribe(asyncio.new_event_loop(), first.id)
    events.unsubscribe(subscriber)
    assert [e.id for e in backlog] == [second.id]
    _, unknown = events.subscribe(asyncio.new_event_loop(), "gone-from-the-buffer")
    assert unknown == [], "after a long gap the client refetches instead"


def test_events_are_filtered_by_what_the_caller_may_read() -> None:
    viewer = Principal(Actor("user:v"), role=Role.VIEWER)
    copy_agent = Principal(Actor("key:c"), scopes=frozenset({"hooks:transfer"}))
    worker = Principal(Actor("key:w"), scopes=frozenset({"resolve:work"}))
    menubar = Principal(Actor("key:m"), scopes=frozenset({"admin:read"}))

    def seen(principal: Principal) -> list[str]:
        kinds = ["project.updated", "software.promoted", "system.backup", "resolve_job.queued"]
        return [k for k in kinds if may_see(principal, events.Event("x", k, {}))]

    assert seen(viewer) == ["project.updated", "software.promoted", "resolve_job.queued"]
    assert seen(copy_agent) == ["software.promoted"]
    assert seen(worker) == ["software.promoted", "resolve_job.queued"]
    assert seen(menubar) == ["software.promoted", "system.backup"]


def test_stream_needs_credentials(client: TestClient) -> None:
    response = client.get("/api/v1/events")
    assert response.status_code == 401


def test_audited_changes_become_events(client: TestClient, admin_headers: H) -> None:
    make_user("pat", Role.PRODUCER)
    producer = login(client, "pat")
    with captured() as got:
        project = client.post(
            "/api/v1/projects", json={"code": "EV-1", "name": "Events"}, headers=producer
        ).json()
        url = f"/api/v1/projects/{project['uuid']}"
        client.post(f"{url}/archive", headers={**producer, "If-Match": "1"})
    assert types(got) == ["project.updated", "project.updated"]
    assert got[-1].data == {"uuid": project["uuid"], "project": project["uuid"]}


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    return make_setup(client, admin_headers)


def test_an_offload_reports_status_and_secures_the_roll(client: TestClient, setup: Setup) -> None:
    with captured() as got:
        copyd = Copyd(client, setup, register(client, setup)["offload"])
        copyd.accept_and_run()
        done = copyd.destinations("completed")
        copyd.event("job.completed", state="completed", destinations=done)
        copyd.upload_log(copyd.log_lines())
    offload = [e.data["status"] for e in got if e.type == "offload.updated"]
    assert offload[:2] == ["registering", "pending"]
    assert offload[-1] == "completed"
    assert "copying" in offload
    secured = [e for e in got if e.type == "roll.secured"]
    assert len(secured) == 1
    assert secured[0].data["project"] == setup.project["uuid"]
    assert secured[0].data["name"] == "A001"


def test_an_issue_is_reported(client: TestClient, setup: Setup) -> None:
    with captured() as got:
        copyd = Copyd(client, setup, register(client, setup)["offload"])
        copyd.accept_and_run()
        done = copyd.destinations("completed", NAS="failed")
        copyd.event("job.completed", state="failed", destinations=done)
    created = [e for e in got if e.type == "issue.created"]
    assert created, types(got)
    assert created[0].data["offload"] == copyd.offload["uuid"]
    assert created[0].data["project"] == setup.project["uuid"]
