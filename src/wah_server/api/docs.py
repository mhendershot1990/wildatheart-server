"""API docs. Open in development; in production only for admins (dev-docs/04).

Browsers can't send our bearer tokens, so production uses HTTP Basic auth (the browser's own
login prompt, over HTTPS via Caddy) checked against admin accounts. Until the admin pages exist,
this is what the menu bar's "Open admin UI" opens.
"""

from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from sqlalchemy import select
from starlette.exceptions import HTTPException

from wah_server.auth.passwords import verify_password
from wah_server.auth.ratelimit import login_limiter
from wah_server.db.engine import transaction
from wah_server.db.types import utcnow
from wah_server.models import Role, User

DOCS_URL = "/api/v1/docs"
OPENAPI_URL = "/api/v1/openapi.json"
REALM = 'Basic realm="wah-server admin", charset="UTF-8"'

basic = HTTPBasic(auto_error=False)


def _is_usable_admin(username: str, password: str) -> bool:
    with transaction(write=False) as db:
        user = db.scalar(select(User).where(User.username == username.lower()))
    if user is None:
        verify_password(None, password)  # same timing as a real check
        return False
    locked = user.locked_until is not None and user.locked_until > utcnow()
    usable = user.role is Role.ADMIN and user.is_active and not user.must_change_password
    return verify_password(user.password_hash, password) and usable and not locked


def require_admin_basic(
    request: Request, credentials: Annotated[HTTPBasicCredentials | None, Depends(basic)]
) -> None:
    if credentials is not None and _is_usable_admin(credentials.username, credentials.password):
        return
    ip = request.client.host if request.client else "unknown"
    if credentials is not None and not login_limiter.allow(f"ip:{ip}"):
        raise HTTPException(429, "Too many login attempts. Wait a minute.")
    raise HTTPException(401, "Admin login required.", headers={"WWW-Authenticate": REALM})


def install_admin_docs(app: FastAPI) -> None:
    """Serve the docs and schema behind admin Basic auth (used when the env is production)."""
    guard = [Depends(require_admin_basic)]

    @app.get(OPENAPI_URL, include_in_schema=False, dependencies=guard)
    def openapi() -> dict[str, Any]:
        return app.openapi()

    @app.get(DOCS_URL, include_in_schema=False, dependencies=guard)
    def docs() -> HTMLResponse:
        return get_swagger_ui_html(openapi_url=OPENAPI_URL, title="wah-server API (admin)")
