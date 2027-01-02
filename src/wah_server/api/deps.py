"""FastAPI dependencies: who is calling, and may they do this?"""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, Query, Request

from wah_server.auth import permissions
from wah_server.auth.principal import Principal
from wah_server.auth.resolve import RequestInfo, apply_touch, needs_touch, resolve, unauthenticated
from wah_server.db.engine import transaction
from wah_server.services.catalog.roles import require_action
from wah_server.services.catalog.schema_file import Action
from wah_server.services.common import PageRequest


def request_info(
    request: Request,
    x_wah_workstation: Annotated[str | None, Header()] = None,
) -> RequestInfo:
    return RequestInfo(
        workstation_uuid=x_wah_workstation,
        request_id=getattr(request.state, "request_id", None),
        ip=request.client.host if request.client else None,
    )


def bearer_token(authorization: Annotated[str | None, Header()] = None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise unauthenticated()
    return token.strip()


def authenticate(request: Request, token: str, info: RequestInfo) -> Principal:
    """Resolve a session token or API key, slide/touch it, and remember who is calling."""
    with transaction(write=False) as db:
        principal, touch = resolve(db, token, info)
    if needs_touch(touch):
        with transaction(write=True) as db:
            apply_touch(db, touch)
    request.state.principal = principal
    return principal


def current_principal(
    request: Request,
    token: Annotated[str, Depends(bearer_token)],
    info: Annotated[RequestInfo, Depends(request_info)],
) -> Principal:
    return authenticate(request, token, info)


def require(capability: str) -> Callable[..., Principal]:
    """Dependency factory: the caller must hold `capability` (see auth/permissions.py)."""
    if capability not in permissions.CAPABILITIES:
        raise ValueError(f"unknown capability {capability!r}")

    def dependency(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        permissions.check(principal, capability)
        return principal

    return dependency


def allowed(action: Action) -> Callable[..., Principal]:
    """Dependency factory: the caller's role in schema.yml can do this."""

    def dependency(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        permissions.check_password_set(principal)
        with transaction(write=False) as db:
            require_action(db, principal.role, action)
        return principal

    return dependency


def if_match(if_match: Annotated[str | None, Header()] = None) -> int | None:
    """The record version a client is editing, from the If-Match header."""
    if if_match is None:
        return None
    try:
        return int(if_match.strip('"W/'))
    except ValueError:
        return None


def page_request(
    limit: Annotated[int, Query(ge=1, le=500)] = 100, cursor: str | None = None
) -> PageRequest:
    """`?limit=&cursor=` for list endpoints (dev-docs/04 Pagination)."""
    return PageRequest(limit=limit, cursor=cursor)
