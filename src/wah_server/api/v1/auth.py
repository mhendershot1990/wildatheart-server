"""Login, logout and password change for people."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header

from wah_server.api.deps import request_info, require
from wah_server.auth.principal import Principal
from wah_server.auth.ratelimit import login_limiter
from wah_server.auth.resolve import RequestInfo
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.schemas.users import LoginRequest, LoginResponse, PasswordChange, UserOut
from wah_server.services import sessions
from wah_server.services.workstations import workstation_id_for

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(
    body: LoginRequest,
    info: Annotated[RequestInfo, Depends(request_info)],
    user_agent: Annotated[str | None, Header()] = None,
) -> LoginResponse:
    if not login_limiter.allow(f"ip:{info.ip}"):
        raise AppError(429, "rate_limited", "Too many login attempts. Wait a minute.")
    with transaction(write=True) as db:
        attempt = sessions.LoginAttempt(
            username=body.username,
            password=body.password,
            ip=info.ip,
            user_agent=user_agent,
            workstation_id=workstation_id_for(db, info.workstation_uuid),
            request_id=info.request_id,
        )
        result = sessions.login(db, attempt)
    if result.error is not None:
        raise result.error  # raised after commit, so failed-login counts are saved
    user, token, expires_at = result.user, result.token, result.expires_at
    if user is None or token is None or expires_at is None:
        raise AppError(500, "internal_error", "Login did not create a session.")
    return LoginResponse(
        token=token,
        expires_at=expires_at,
        must_change_password=user.must_change_password,
        user=UserOut.model_validate(user),
    )


def _session_id(principal: Principal) -> int:
    if principal.session_id is None:
        raise AppError(403, "forbidden", "Only a logged-in person can do this.")
    return principal.session_id


@router.post("/logout", status_code=204)
def logout(principal: Annotated[Principal, Depends(require("session.self"))]) -> None:
    with transaction(write=True) as db:
        sessions.logout(db, principal.actor, _session_id(principal))


@router.post("/change-password", response_model=UserOut)
def change_password(
    body: PasswordChange,
    principal: Annotated[Principal, Depends(require("session.self"))],
) -> UserOut:
    passwords = (body.current_password, body.new_password)
    with transaction(write=True) as db:
        user = sessions.change_password(db, principal.actor, _session_id(principal), passwords)
        return UserOut.model_validate(user)
