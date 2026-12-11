"""Who is using the admin pages: the `wah_session` cookie, resolved like a bearer token."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import Request, Response
from starlette.datastructures import FormData

from wah_server.admin_ui import csrf
from wah_server.api.deps import authenticate
from wah_server.auth import permissions
from wah_server.auth.principal import Actor, Principal
from wah_server.auth.resolve import RequestInfo
from wah_server.auth.tokens import api_key_prefix
from wah_server.config import get_settings
from wah_server.errors import AppError

COOKIE = "wah_session"
LOGIN_URL = "/admin/login"
PASSWORD_URL = "/admin/password"  # noqa: S105 — a page URL, not a password


class LoginRequiredError(Exception):
    """No valid session: send the browser to the login page."""


class PasswordChangeRequiredError(Exception):
    """The user must set their own password before doing anything else."""


class PageForbiddenError(Exception):
    """Signed in, but not allowed here (or the form's CSRF token is wrong)."""

    def __init__(self, message: str = "You don't have access to this page.") -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class UiUser:
    principal: Principal
    token: str

    @property
    def actor(self) -> Actor:
        return self.principal.actor

    @property
    def csrf_token(self) -> str:
        return csrf.token_for(self.token)


@dataclass(frozen=True)
class UiPost:
    """A signed-in user's form submission whose CSRF token has been checked."""

    user: UiUser
    form: FormData


def is_secure() -> bool:
    return get_settings().env == "production"


def set_session_cookie(response: Response, token: str) -> None:
    # The server decides expiry (sliding); the cookie only needs to outlive the hard limit.
    response.set_cookie(
        COOKIE,
        token,
        max_age=get_settings().session_max_days * 86400,
        path="/",
        secure=is_secure(),
        httponly=True,
        samesite="strict",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", secure=is_secure(), httponly=True, samesite="strict")


def browser_info(request: Request) -> RequestInfo:
    """Browsers never send X-WAH-Workstation, so pages are not tied to a workstation."""
    return RequestInfo(
        workstation_uuid=None,
        request_id=getattr(request.state, "request_id", None),
        ip=request.client.host if request.client else None,
    )


def signed_in(request: Request) -> UiUser:
    """Dependency: the cookie's user, even one who must still change their password."""
    token = request.cookies.get(COOKIE)
    if not token or api_key_prefix(token) is not None:  # API keys never work as cookies
        raise LoginRequiredError
    try:
        principal = authenticate(request, token, browser_info(request))
    except AppError as exc:
        raise LoginRequiredError from exc
    if not principal.is_user:
        raise LoginRequiredError
    return UiUser(principal, token)


def _check_access(user: UiUser, capability: str | None) -> None:
    if capability is None:
        return
    if user.principal.must_change_password:
        raise PasswordChangeRequiredError
    if not permissions.is_allowed(user.principal, capability):
        raise PageForbiddenError


def _known(capability: str | None) -> None:
    if capability is not None and capability not in permissions.CAPABILITIES:
        raise ValueError(f"unknown capability {capability!r}")


def page(capability: str) -> Callable[[Request], UiUser]:
    """Dependency factory for a page (GET): signed in, password set, holds `capability`."""
    _known(capability)

    def dependency(request: Request) -> UiUser:
        user = signed_in(request)
        _check_access(user, capability)
        return user

    return dependency


def form(capability: str | None) -> Callable[[Request], Awaitable[UiPost]]:
    """Dependency factory for a form POST: like `page`, plus a valid CSRF token.

    `None` means any signed-in user (logout, change password).
    """
    _known(capability)

    async def dependency(request: Request) -> UiPost:
        user = signed_in(request)
        _check_access(user, capability)
        data = await request.form()
        submitted = data.get(csrf.FIELD)
        if not csrf.is_valid(user.token, submitted if isinstance(submitted, str) else None):
            raise PageForbiddenError(
                "This form has expired. Go back, reload the page and try again."
            )
        return UiPost(user, data)

    return dependency
