"""One client's SSE stream: replay, then live events it may read (dev-docs/04 Live events)."""

import asyncio
from collections.abc import AsyncIterator, Callable

from fastapi.sse import ServerSentEvent
from starlette.concurrency import run_in_threadpool

from wah_server.auth.permissions import is_allowed
from wah_server.auth.principal import Principal
from wah_server.auth.resolve import RequestInfo, resolve
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.services import events

# How often an idle stream checks that its session or key is still valid. FastAPI sends its
# own keep-alive comment every 15 s.
RECHECK_S = 60.0
RETRY_MS = 3_000
# Event type prefix -> capabilities that may see it (any one); everything else is project data.
READERS: dict[str, tuple[str, ...]] = {
    "software": ("software.read",),
    "system": ("admin.read",),
    "resolve_job": ("projects.read", "resolve.work"),
}
PROJECT_READERS = ("projects.read",)

CredentialCheck = Callable[[], bool]


def may_see(principal: Principal, event: events.Event) -> bool:
    """Whether the caller may read this event's kind of data."""
    readers = READERS.get(event.type.split(".")[0], PROJECT_READERS)
    return any(is_allowed(principal, capability) for capability in readers)


def credentials_valid(token: str, info: RequestInfo) -> bool:
    """The token still resolves (not expired or revoked), without sliding its expiry."""
    try:
        with transaction(write=False) as db:
            resolve(db, token, info)
    except AppError:
        return False
    return True


async def stream(
    principal: Principal, last_event_id: str | None, still_valid: CredentialCheck
) -> AsyncIterator[ServerSentEvent]:
    """Replayed events after `last_event_id`, then live ones, until the client goes away
    or its credentials stop being valid (it then reconnects and gets 401)."""
    subscriber, backlog = events.subscribe(asyncio.get_running_loop(), last_event_id)
    try:
        yield ServerSentEvent(comment="connected", retry=RETRY_MS)
        for event in backlog:
            if may_see(principal, event):
                yield _sse(event)
        async for event in _live(subscriber, still_valid):
            if may_see(principal, event):
                yield _sse(event)
    finally:
        events.unsubscribe(subscriber)


async def _live(
    subscriber: events.Subscriber, still_valid: CredentialCheck
) -> AsyncIterator[events.Event]:
    while True:
        try:
            event = await asyncio.wait_for(subscriber.queue.get(), RECHECK_S)
        except TimeoutError:
            if not await run_in_threadpool(still_valid):
                return
            continue
        yield event


def _sse(event: events.Event) -> ServerSentEvent:
    return ServerSentEvent(event=event.type, id=event.id, data=event.data)
