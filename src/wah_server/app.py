"""FastAPI application factory. Run with: uvicorn wah_server.app:create_app --factory"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid7

from fastapi import FastAPI, Request, Response

from wah_server import __version__
from wah_server.admin_ui import install_admin_ui
from wah_server.api.docs import DOCS_URL, OPENAPI_URL, install_admin_docs
from wah_server.api.hooks import router as hooks_router
from wah_server.api.v1 import router as v1_router
from wah_server.api.v2 import router as v2_router
from wah_server.config import get_settings
from wah_server.db.engine import dispose_engine
from wah_server.db.lock import ServerLock
from wah_server.errors import AppError, error_response, install_error_handlers
from wah_server.tasks import watchdog_loop

Handler = Callable[[Request], Awaitable[Response]]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    lock = ServerLock(settings.db_path)
    lock.acquire()  # refuse to start twice, and block `restore` while running
    watchdog = None
    if settings.watchdog_interval_s > 0:
        watchdog = asyncio.create_task(watchdog_loop(settings.watchdog_interval_s))
    try:
        yield
    finally:
        if watchdog is not None:
            watchdog.cancel()
        dispose_engine()
        lock.release()


async def request_id_middleware(request: Request, call_next: Handler) -> Response:
    request_id = request.headers.get("x-request-id") or str(uuid7())
    request.state.request_id = request_id[:36]
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


UPLOAD_SUFFIXES = ("/manifest", "/transfer-log", "/clip-metadata", "/copy-plan/preview")


async def body_limit_middleware(request: Request, call_next: Handler) -> Response:
    settings = get_settings()
    is_upload = request.url.path.endswith(UPLOAD_SUFFIXES)
    limit = settings.max_upload_bytes if is_upload else settings.max_body_bytes
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > limit:
        return error_response(request, AppError(413, "body_too_large", "Request body too large."))
    return await call_next(request)


def create_app() -> FastAPI:
    production = get_settings().env == "production"
    app = FastAPI(
        title="wah-server",
        version=__version__,
        lifespan=lifespan,
        openapi_url=None if production else OPENAPI_URL,
        docs_url=None if production else DOCS_URL,
        redoc_url=None,
    )
    if production:
        install_admin_docs(app)
    install_error_handlers(app)
    app.middleware("http")(body_limit_middleware)
    app.middleware("http")(request_id_middleware)  # added last = runs first
    app.include_router(v1_router)
    app.include_router(v2_router)
    app.include_router(hooks_router)
    install_admin_ui(app)
    return app
