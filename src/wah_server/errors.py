"""One error shape for every API response: {"error": {code, message, details, request_id}}."""

import logging
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger(__name__)


class AppError(Exception):
    """An expected failure that maps directly to an HTTP error response."""

    def __init__(
        self, status: int, code: str, message: str, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}


def error_response(request: Request, error: AppError) -> JSONResponse:
    body = {
        "error": {
            "code": error.code,
            "message": error.message,
            "details": error.details,
            "request_id": getattr(request.state, "request_id", None),
        }
    }
    return JSONResponse(body, status_code=error.status)


# Starlette types every handler as (Request, Exception); each is registered for one type only.
async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    return error_response(request, cast(AppError, exc))


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    errors = cast(RequestValidationError, exc).errors()
    fields = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in errors]
    error = AppError(422, "validation_failed", "Request validation failed.", {"fields": fields})
    return error_response(request, error)


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    http = cast(StarletteHTTPException, exc)
    codes = {401: "unauthenticated", 404: "not_found", 405: "method_not_allowed"}
    error = AppError(http.status_code, codes.get(http.status_code, "http_error"), str(http.detail))
    response = error_response(request, error)
    response.headers.update(http.headers or {})  # e.g. WWW-Authenticate for the docs login
    return response


async def _unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    log.exception("Unhandled error", exc_info=exc)
    return error_response(request, AppError(500, "internal_error", "Internal server error."))


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(Exception, _unexpected_error)
