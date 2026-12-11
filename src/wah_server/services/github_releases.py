"""Reading GitHub releases and downloading their assets (stdlib only; dev-docs/07)."""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

CHUNK = 1024 * 1024


@dataclass(frozen=True)
class Release:
    version: str  # tag without a leading "v"
    assets: dict[str, str]  # asset name -> API download URL


class ReleaseSource(Protocol):
    def releases(self, repo: str) -> list[Release]: ...

    def download(self, url: str, destination: Path) -> None: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_: Any, **__: Any) -> None:
        return None  # let the 302 surface so we can follow it without the token


class GitHubReleases:
    """Private repos: the token goes to api.github.com only, never to the storage redirect."""

    def __init__(self, token: str, api_url: str = "https://api.github.com") -> None:
        self.token = token
        self.api_url = api_url.rstrip("/")
        self.opener = urllib.request.build_opener(_NoRedirect)

    def releases(self, repo: str) -> list[Release]:
        url = f"{self.api_url}/repos/{repo}/releases?per_page=10"
        with self.opener.open(self._request(url, "application/vnd.github+json"), timeout=30) as r:
            items = json.load(r)
        return [
            Release(
                version=str(item["tag_name"]).removeprefix("v"),
                assets={a["name"]: a["url"] for a in item.get("assets", [])},
            )
            for item in items
            if not item.get("draft") and not item.get("prerelease")
        ]

    def download(self, url: str, destination: Path) -> None:
        request = self._request(url, "application/octet-stream")
        try:
            response = self.opener.open(request, timeout=60)
        except urllib.error.HTTPError as error:
            if error.code not in {301, 302, 303, 307, 308}:
                raise
            response = urllib.request.urlopen(error.headers["Location"], timeout=60)  # noqa: S310
        with response, destination.open("wb") as out:
            while chunk := response.read(CHUNK):
                out.write(chunk)

    def _request(self, url: str, accept: str) -> urllib.request.Request:
        headers = {
            "Accept": accept,
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "wah-server",
        }
        return urllib.request.Request(url, headers=headers)  # noqa: S310 - https API URL
