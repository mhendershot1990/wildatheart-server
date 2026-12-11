"""Errors as pages (not JSON) under /admin, and the security headers every page gets."""

from collections.abc import Awaitable, Callable
from typing import cast

from fastapi import Request, Response
from fastapi.responses import RedirectResponse

from wah_server.admin_ui.rendering import render
from wah_server.admin_ui.session import (
    COOKIE,
    LOGIN_URL,
    PASSWORD_URL,
    PageForbiddenError,
    clear_session_cookie,
)
from wah_server.errors import AppError, app_error_handler

Handler = Callable[[Request], Awaitable[Response]]

# No script at all: the pages are plain HTML forms. Styles only from our own stylesheet.
CSP = (
    "default-src 'self'; script-src 'none'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def is_ui_path(path: str) -> bool:
    return path == "/admin" or path.startswith("/admin/")


async def security_headers_middleware(request: Request, call_next: Handler) -> Response:
    response = await call_next(request)
    if not is_ui_path(request.url.path):
        return response
    response.headers.update(SECURITY_HEADERS)
    if not request.url.path.startswith("/admin/static/"):
        response.headers["Cache-Control"] = "no-store"  # pages may show one-time secrets
    return response


async def login_required(request: Request, _: Exception) -> Response:
    response = RedirectResponse(LOGIN_URL, status_code=303)
    if request.cookies.get(COOKIE):
        clear_session_cookie(response)  # expired or revoked
    return response


async def password_change_required(_request: Request, _: Exception) -> Response:
    return RedirectResponse(PASSWORD_URL, status_code=303)


async def page_forbidden(request: Request, exc: Exception) -> Response:
    message = cast(PageForbiddenError, exc).message
    return render(request, "error.html", None, {"title": "Not allowed", "message": message}, 403)


async def app_error_page(request: Request, exc: Exception) -> Response:
    """AppErrors that no page caught itself (e.g. an unknown id) become an error page."""
    if not is_ui_path(request.url.path):
        return await app_error_handler(request, exc)
    error = cast(AppError, exc)
    context = {"title": "Something went wrong", "message": error.message}
    return render(request, "error.html", None, context, error.status)
