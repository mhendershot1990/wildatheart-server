"""HTTP calls to wah-server: stdlib urllib, with the OS trust store (truststore) for TLS.

Caddy's internal root CA is trusted in the macOS System keychain, so `truststore` is what makes
https://wah-db.local verify without disabling certificate checks.
"""

import json
import os
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from typing import Any

from wah_server import __version__

DEFAULT_URL = "https://wah-db.local"
TIMEOUT_SECONDS = 5


class UnreachableError(Exception):
    """No HTTP answer at all: DNS, connection, TLS or timeout."""


class ApiError(Exception):
    """The server answered with an error status."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


def server_url() -> str:
    return os.environ.get("WAH_MENUBAR_URL", DEFAULT_URL).rstrip("/")


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


@dataclass(frozen=True)
class Health:
    version: str
    schema_revision: str | None
    db_ok: bool
    last_backup_at: datetime | None
    last_backup_ok: bool | None

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Health:
        return cls(
            version=data["version"],
            schema_revision=data.get("schema_revision"),
            db_ok=data["db_ok"],
            last_backup_at=_time(data.get("last_backup_at")),
            last_backup_ok=data.get("last_backup_ok"),
        )


@dataclass(frozen=True)
class Summary:
    started_at: datetime | None
    last_backup_error: str | None
    active_users: int
    active_api_keys: int
    workstations: int

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Summary:
        return cls(
            started_at=_time(data.get("started_at")),
            last_backup_error=data.get("last_backup_error"),
            active_users=data["active_users"],
            active_api_keys=data["active_api_keys"],
            workstations=data["workstations"],
        )


@dataclass(frozen=True)
class Poll:
    """What one round of polling saw. `problem` says why something is missing."""

    health: Health | None
    summary: Summary | None = None
    problem: str | None = None
    software: dict[str, str] | None = None  # promoted builds: package -> version


@cache
def _ssl_context() -> ssl.SSLContext:
    import truststore  # pyright: ignore[reportMissingImports]  # optional "menubar" extra

    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _error_message(error: urllib.error.HTTPError) -> str:
    try:
        return json.load(error)["error"]["message"]
    except ValueError, KeyError, TypeError:
        return error.reason or "error"


@dataclass(frozen=True)
class Client:
    base_url: str
    api_key: str | None = field(default=None, repr=False)  # never printed or logged

    def health(self) -> Health:
        return Health.from_json(self._call("GET", "/api/v1/health"))

    def summary(self) -> Summary:
        return Summary.from_json(self._call("GET", "/api/v1/admin/summary"))

    def start_backup(self) -> None:
        self._call("POST", "/api/v1/admin/backups")

    def software(self) -> dict[str, str]:
        """The builds workstations are being told to run, by package."""
        builds = self._call("GET", "/api/v1/software")
        return {str(b["package"]): str(b["version"]) for b in builds}

    def start_software_sync(self) -> None:
        self._call("POST", "/api/v1/admin/software/sync")

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": f"wah-menubar/{__version__}"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _call(self, method: str, path: str) -> Any:  # a JSON object, or a list for /software
        request = urllib.request.Request(  # noqa: S310 — URL is our own server, http(s) only
            self.base_url + path, method=method, headers=self._headers()
        )
        context = _ssl_context() if request.type == "https" else None
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS, context=context) as r:  # noqa: S310
                return json.load(r)
        except urllib.error.HTTPError as exc:
            raise ApiError(exc.code, _error_message(exc)) from None
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise UnreachableError(f"Server unreachable: {reason}") from None
        except ValueError:
            raise ApiError(0, "invalid JSON from server") from None


def poll(client: Client) -> Poll:
    """Health first (public); then the summary, which needs the API key."""
    try:
        health = client.health()
    except (UnreachableError, ApiError) as exc:
        return Poll(health=None, problem=str(exc))
    if not client.api_key:
        return Poll(health=health, problem="No API key: run `wah-menubar install`")
    try:
        summary = client.summary()
    except (UnreachableError, ApiError) as exc:
        return Poll(health=health, problem=f"Summary unavailable ({exc})")
    try:
        software = client.software()
    except UnreachableError, ApiError:
        software = None  # an older server without software distribution
    return Poll(health=health, summary=summary, software=software)
