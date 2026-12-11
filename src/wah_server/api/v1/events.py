"""GET /api/v1/events: the live Server-Sent Events stream (dev-docs/04 Live events)."""

from collections.abc import AsyncIterator
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from fastapi.sse import EventSourceResponse, ServerSentEvent

from wah_server.api.deps import bearer_token, request_info, require
from wah_server.auth.principal import Principal
from wah_server.auth.resolve import RequestInfo
from wah_server.services import event_stream

router = APIRouter(tags=["events"])
Listener = Annotated[Principal, Depends(require("events.read"))]


@router.get("/events", response_class=EventSourceResponse)
async def live_events(
    principal: Listener,
    token: Annotated[str, Depends(bearer_token)],
    info: Annotated[RequestInfo, Depends(request_info)],
    last_event_id: Annotated[str | None, Header()] = None,
) -> AsyncIterator[ServerSentEvent]:
    still_valid = partial(event_stream.credentials_valid, token, info)
    async for event in event_stream.stream(principal, last_event_id, still_valid):
        yield event
