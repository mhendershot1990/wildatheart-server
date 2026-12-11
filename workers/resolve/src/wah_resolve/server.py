"""The wah-server's Resolve worker API (dev-docs/04 Resolve jobs), over plain urllib.

A headless worker authenticates with an API key that has the `resolve:work` scope (and
`projects:read`) and names its workstation in X-WAH-Workstation on every request.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol, cast

type Json = dict[str, Any]
TIMEOUT = 30.0


class ServerError(RuntimeError):
    """The server answered with an error (`code` from its error body), or couldn't be reached
    (status 0)."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code


class Server(Protocol):
    """What the job loop needs from the server; the tests use an in-memory fake."""

    def claim(self, body: Json) -> Json | None: ...
    def heartbeat(self, job: str) -> Json: ...
    def report_step(self, job: str, index: int, body: Json) -> Json: ...
    def report_item(self, job: str, item: str, body: Json) -> Json: ...
    def request_output(self, job: str, body: Json) -> Json: ...
    def complete(self, job: str, body: Json) -> Json: ...
    def preset_file(self, preset: str) -> bytes: ...


@dataclass(frozen=True)
class HttpServer:
    """The real server at `base_url` (e.g. http://127.0.0.1:8000)."""

    base_url: str
    api_key: str
    workstation: str
    timeout: float = TIMEOUT

    def claim(self, body: Json) -> Json | None:
        found = self._json("POST", "/resolve-jobs/claim", body)
        return found or None  # 204: nothing to do

    def heartbeat(self, job: str) -> Json:
        return self._json("POST", f"/resolve-jobs/{job}/heartbeat", None)

    def report_step(self, job: str, index: int, body: Json) -> Json:
        return self._json("POST", f"/resolve-jobs/{job}/steps/{index}", body)

    def report_item(self, job: str, item: str, body: Json) -> Json:
        return self._json("PATCH", f"/resolve-jobs/{job}/items/{item}", body)

    def request_output(self, job: str, body: Json) -> Json:
        return self._json("POST", f"/resolve-jobs/{job}/outputs", body)

    def complete(self, job: str, body: Json) -> Json:
        return self._json("POST", f"/resolve-jobs/{job}/complete", body)

    def preset_file(self, preset: str) -> bytes:
        return self._send("GET", f"/render-presets/{preset}/file", None)

    def _json(self, method: str, path: str, body: Json | None) -> Json:
        raw = self._send(method, path, body)
        return cast(Json, json.loads(raw)) if raw else {}

    def _send(self, method: str, path: str, body: Json | None) -> bytes:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-WAH-Workstation": self.workstation,
            "Accept": "application/json",
        }
        data = None if body is None else json.dumps(body).encode()
        if data is not None:
            headers["Content-Type"] = "application/json"
        url = f"{self.base_url.rstrip('/')}/api/v1{path}"
        request = urllib.request.Request(url, data, headers, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310
                return cast(bytes, response.read())
        except urllib.error.HTTPError as error:
            raise _server_error(error) from error
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            raise ServerError(0, "unreachable", str(error)) from error


def _server_error(error: urllib.error.HTTPError) -> ServerError:
    """The server's {"error": {code, message}} body, else the HTTP reason."""
    try:
        body = cast(Json, json.loads(error.read() or b"{}"))
        detail = cast(Json, body["error"])
        return ServerError(error.code, str(detail["code"]), str(detail.get("message", "")))
    except ValueError, KeyError, TypeError:
        return ServerError(error.code, "http_error", str(error.reason))
