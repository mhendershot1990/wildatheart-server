"""Live events: staged in a write, published on commit, filtered and replayed (dev-docs/04)."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from wah_server.auth.principal import Actor, Principal
from wah_server.db.engine import transaction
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


def test_events_wait_for_commit_and_vanish_on_rollback() -> None:
    with captured() as got:
        with transaction(write=True) as db:
            events.stage(db, "system.backup", {"uuid": "p1", "status": "active"})
            events.stage(db, "system.backup", {"uuid": "p1", "status": "archived"})
            assert got == []
        with pytest.raises(RuntimeError), transaction(write=True) as db:
            events.stage(db, "system.backup", {"uuid": "p2"})
            raise RuntimeError
    assert [e.data for e in got] == [{"uuid": "p1", "status": "archived"}], "last one wins"


def test_replay_after_last_event_id() -> None:
    first = events.publish("system.backup", {"uuid": "a"})
    second = events.publish("system.backup", {"uuid": "b"})
    subscriber, backlog = events.subscribe(asyncio.new_event_loop(), first.id)
    events.unsubscribe(subscriber)
    assert [e.id for e in backlog] == [second.id]
    _, unknown = events.subscribe(asyncio.new_event_loop(), "gone-from-the-buffer")
    assert unknown == [], "after a long gap the client refetches instead"


def test_events_are_filtered_by_what_the_caller_may_read() -> None:
    viewer = Principal(Actor("user:v"), role="viewer")
    menubar = Principal(Actor("key:m"), scopes=frozenset({"admin:read"}))

    def seen(principal: Principal) -> list[str]:
        kinds = ["software.promoted", "system.backup"]
        return [k for k in kinds if may_see(principal, events.Event("x", k, {}))]

    assert seen(viewer) == ["software.promoted"]
    assert seen(menubar) == ["software.promoted", "system.backup"]


def test_stream_needs_credentials(client: TestClient) -> None:
    response = client.get("/api/v1/events")
    assert response.status_code == 401


def test_audited_changes_become_events(client: TestClient, admin_headers: H) -> None:
    with captured() as got:
        client.post("/api/v1/admin/backups", headers=admin_headers)
        client.get("/api/v1/me", headers=admin_headers)
    assert [(e.type, e.data) for e in got] == [("system.backup", {"status": "ok"})]
