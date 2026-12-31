"""Log in, log out and change your own password, in the browser."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from wah_server.admin_ui import csrf
from wah_server.admin_ui.rendering import build, render, text
from wah_server.admin_ui.session import (
    LOGIN_URL,
    PageForbiddenError,
    UiPost,
    UiUser,
    browser_info,
    clear_session_cookie,
    form,
    is_secure,
    set_session_cookie,
    signed_in,
)
from wah_server.auth.ratelimit import login_limiter
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.schemas.users import LoginRequest
from wah_server.services import sessions

FIRST_PAGE = "/admin/assets"
router = APIRouter()
SignedIn = Annotated[UiUser, Depends(signed_in)]
SignedInPost = Annotated[UiPost, Depends(form(None))]
FormField = Annotated[str, Form()]


def _login_page(request: Request, error: AppError | None = None, username: str = "") -> Response:
    token = csrf.new_login_token()
    context = {"login_token": token, "error": error, "username": username}
    response = render(request, "login.html", None, context, error.status if error else 200)
    response.set_cookie(
        csrf.LOGIN_COOKIE,
        token,
        path=LOGIN_URL,
        secure=is_secure(),
        httponly=True,
        samesite="strict",
    )
    return response


def _start_session(request: Request, username: str, password: str) -> str:
    """Same checks as POST /api/v1/auth/login: rate limit, lockout, failure counting, audit."""
    info = browser_info(request)
    if not login_limiter.allow(f"ip:{info.ip}"):
        raise AppError(429, "rate_limited", "Too many login attempts. Wait a minute.")
    body = build(LoginRequest, {"username": username, "password": password})
    attempt = sessions.LoginAttempt(
        username=body.username,
        password=body.password,
        ip=info.ip,
        user_agent=request.headers.get("user-agent"),
        workstation_id=None,
        request_id=info.request_id,
    )
    with transaction(write=True) as db:
        result = sessions.login(db, attempt)
    if result.error is not None:
        raise result.error  # raised after commit, so failed-login counts are saved
    if result.token is None:
        raise AppError(500, "internal_error", "Login did not create a session.")
    return result.token


@router.get("/login")
def login_page(request: Request) -> Response:
    return _login_page(request)


@router.post("/login")
def login(
    request: Request, username: FormField = "", password: FormField = "", csrf_token: FormField = ""
) -> Response:
    if not csrf.login_token_matches(request.cookies.get(csrf.LOGIN_COOKIE), csrf_token):
        raise PageForbiddenError("The login form expired. Reload the page and try again.")
    try:
        token = _start_session(request, username, password)
    except AppError as error:
        return _login_page(request, error, username)
    response = RedirectResponse(FIRST_PAGE, status_code=303)
    set_session_cookie(response, token)
    response.delete_cookie(
        csrf.LOGIN_COOKIE, path=LOGIN_URL, secure=is_secure(), httponly=True, samesite="strict"
    )
    return response


def _session_id(user: UiUser) -> int:
    if user.principal.session_id is None:
        raise AppError(403, "forbidden", "Only a logged-in person can do this.")
    return user.principal.session_id


@router.post("/logout")
def logout(post: SignedInPost) -> Response:
    with transaction(write=True) as db:
        sessions.logout(db, post.user.actor, _session_id(post.user))
    response = RedirectResponse(LOGIN_URL, status_code=303)
    clear_session_cookie(response)
    return response


@router.get("/password")
def password_page(request: Request, me: SignedIn) -> HTMLResponse:
    return render(request, "password.html", me)


@router.post("/password")
def change_password(request: Request, post: SignedInPost) -> Response:
    current = text(post.form, "current_password", strip=False)
    new = text(post.form, "new_password", strip=False)
    try:
        if new != text(post.form, "repeat_password", strip=False):
            raise AppError(422, "mismatch", "The new passwords don't match.")
        with transaction(write=True) as db:
            sessions.change_password(db, post.user.actor, _session_id(post.user), (current, new))
    except AppError as error:
        return render(request, "password.html", post.user, {"error": error}, error.status)
    return RedirectResponse(FIRST_PAGE, status_code=303)
