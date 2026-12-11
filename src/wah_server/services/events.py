"""Live events (dev-docs/04 Live events): staged inside a write, fanned out once it commits.

A service calls `stage(db, type, data)` next to the change it describes. Nothing leaves the
process until the transaction commits, so a rolled-back change never produces an event. One
server process (dev-docs/01), so the fan-out is in memory: every open stream has a queue, and
the last 10 minutes are kept for `Last-Event-ID` replay.
"""

import asyncio
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from wah_server.db.base import new_uuid

REPLAY_S = 600.0
MAX_BUFFERED = 10_000  # bounds memory if something floods events
QUEUE_SIZE = 1_000  # a client this far behind misses events and refetches on reconnect
PENDING = "wah_pending_events"


@dataclass(frozen=True)
class Event:
    id: str
    type: str
    data: dict[str, Any]
    at: float = field(default_factory=time.monotonic)


@dataclass(eq=False)
class Subscriber:
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[Event] = field(default_factory=lambda: asyncio.Queue(QUEUE_SIZE))


_lock = threading.Lock()
_buffer: deque[Event] = deque()
_subscribers: set[Subscriber] = set()


def stage(db: Session | None, event_type: str, data: dict[str, Any]) -> None:
    """Queue an event on the open transaction; it is published only if that commits."""
    if db is None:
        return
    db.info.setdefault(PENDING, {})[(event_type, data.get("uuid"))] = data


def publish(event_type: str, data: dict[str, Any]) -> Event:
    """Send an event to every open stream now and keep it for replay."""
    event = Event(new_uuid(), event_type, data)
    with _lock:
        _buffer.append(event)
        _prune(event.at)
        subscribers = list(_subscribers)
    for subscriber in subscribers:
        try:
            subscriber.loop.call_soon_threadsafe(_offer, subscriber.queue, event)
        except RuntimeError:  # its event loop has closed; unsubscribe will follow
            continue
    return event


def subscribe(
    loop: asyncio.AbstractEventLoop, last_event_id: str | None
) -> tuple[Subscriber, list[Event]]:
    """A new stream's queue, and the buffered events after `last_event_id` (none if unknown)."""
    subscriber = Subscriber(loop)
    with _lock:
        _subscribers.add(subscriber)
        backlog = _after(last_event_id)
    return subscriber, backlog


def unsubscribe(subscriber: Subscriber) -> None:
    """Stop sending events to a closed stream."""
    with _lock:
        _subscribers.discard(subscriber)


def _after(last_event_id: str | None) -> list[Event]:
    ids = [e.id for e in _buffer]
    if last_event_id is None or last_event_id not in ids:
        return []
    return list(_buffer)[ids.index(last_event_id) + 1 :]


def _prune(now: float) -> None:
    while _buffer and (now - _buffer[0].at > REPLAY_S or len(_buffer) > MAX_BUFFERED):
        _buffer.popleft()


def _offer(queue: asyncio.Queue[Event], event: Event) -> None:
    try:
        queue.put_nowait(event)
    except asyncio.QueueFull:
        return


@sa_event.listens_for(Session, "after_commit")
def _publish_staged(session: Session) -> None:
    # Several changes to one thing in a transaction (reconciling -> completed) send only the last.
    for (event_type, _), data in session.info.pop(PENDING, {}).items():
        publish(event_type, data)


@sa_event.listens_for(Session, "after_rollback")
def _drop_staged(session: Session) -> None:
    session.info.pop(PENDING, None)
