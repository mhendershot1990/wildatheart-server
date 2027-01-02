"""Software distribution: sync to the NAS, promote, retire, serve (dev-docs/07)."""

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.ui_helpers import post_form, ui_login
from wah_server.auth.principal import Actor
from wah_server.config import get_settings
from wah_server.services.github_releases import Release
from wah_server.services.software_sync import run_sync, store_token

H = dict[str, str]
LAUNCHER = "studio/wildatheart-launcher"
PLUGIN = "studio/resolve-plugin"


class FakeGitHub:
    """Releases per repo; asset URLs are keys into `files`."""

    def __init__(self) -> None:
        self.repos: dict[str, list[Release]] = {LAUNCHER: [], PLUGIN: []}
        self.files: dict[str, bytes] = {}

    def add(
        self,
        repo: str,
        version: str,
        payload: bytes,
        *,
        bad_sum: bool = False,
        min_api: str | None = None,
    ) -> None:
        name = f"WAH-{version}.zip"
        digest = hashlib.sha256(b"tampered" if bad_sum else payload).hexdigest()
        assets = {name: f"{repo}/{name}", f"{name}.sha256": f"{repo}/{name}.sha256"}
        self.files[assets[name]] = payload
        self.files[assets[f"{name}.sha256"]] = f"{digest}  {name}\n".encode()
        if min_api:
            assets["release.json"] = f"{repo}/{version}/release.json"
            self.files[assets["release.json"]] = json.dumps({"min_server_api": min_api}).encode()
        self.repos[repo].insert(0, Release(version=version, assets=assets))

    def releases(self, repo: str) -> list[Release]:
        return self.repos[repo]

    def download(self, url: str, destination: Path) -> None:
        destination.write_bytes(self.files[url])


@pytest.fixture
def nas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "nas" / "_WildAtHeart" / "software"
    monkeypatch.setenv("WAH_SOFTWARE_DIR", str(folder))
    monkeypatch.setenv("WAH_SOFTWARE_LAUNCHER_REPO", LAUNCHER)
    monkeypatch.setenv("WAH_SOFTWARE_PLUGIN_REPO", PLUGIN)
    get_settings.cache_clear()
    return folder


def _sync(github: FakeGitHub) -> list[str]:
    report = run_sync(get_settings(), Actor.system("test"), github)
    return report.added + report.errors


def test_sync_downloads_verifies_and_skips_known(nas: Path) -> None:
    github = FakeGitHub()
    github.add(LAUNCHER, "0.5.0", b"launcher-bits")
    github.add(PLUGIN, "0.3.1", b"plugin-bits")
    github.add(LAUNCHER, "0.6.0", b"evil", bad_sum=True)
    result = _sync(github)
    assert "launcher 0.5.0" in result and "resolve_plugin 0.3.1" in result
    assert any(line.startswith("launcher 0.6.0: checksum mismatch") for line in result)
    assert (nas / "launcher" / "0.5.0" / "WAH-0.5.0.zip").read_bytes() == b"launcher-bits"
    assert not (nas / "launcher" / "0.6.0").exists(), "a bad build never lands on the NAS"
    assert not list((nas / "launcher").glob(".incoming-*"))
    again = _sync(github)
    assert len(again) == 1, "known builds are skipped"
    assert again[0].startswith("launcher 0.6.0: checksum mismatch"), "a bad build keeps failing"


def test_promote_retire_and_serve(client: TestClient, admin_headers: H, nas: Path) -> None:
    github = FakeGitHub()
    github.add(LAUNCHER, "0.5.0", b"one")
    github.add(LAUNCHER, "0.6.0", b"two")
    github.add(LAUNCHER, "9.0.0", b"future", min_api="3.0")
    _sync(github)
    builds = {
        b["version"]: b for b in client.get("/api/v1/admin/software", headers=admin_headers).json()
    }
    assert {b["status"] for b in builds.values()} == {"available"}
    assert client.get("/api/v1/software", headers=admin_headers).json() == []

    promote = "/api/v1/admin/software/{}/promote"
    client.post(promote.format(builds["0.5.0"]["uuid"]), headers=admin_headers)
    client.post(promote.format(builds["0.6.0"]["uuid"]), headers=admin_headers)
    served = client.get("/api/v1/software", headers=admin_headers).json()
    assert [(s["version"], s["status"]) for s in served] == [("0.6.0", "promoted")]
    assert served[0]["nas_relative_path"] == "_WildAtHeart/software/launcher/0.6.0/WAH-0.6.0.zip"
    assert served[0]["sha256"] == hashlib.sha256(b"two").hexdigest()

    future = client.post(promote.format(builds["9.0.0"]["uuid"]), headers=admin_headers)
    assert future.json()["error"]["code"] == "incompatible_release"
    client.post(f"/api/v1/admin/software/{builds['0.6.0']['uuid']}/retire", headers=admin_headers)
    assert client.get("/api/v1/software", headers=admin_headers).json() == []
    again = client.post(promote.format(builds["0.6.0"]["uuid"]), headers=admin_headers)
    assert again.json()["error"]["code"] == "release_retired"


def test_any_key_can_read_but_only_admins_manage(client: TestClient, admin_headers: H) -> None:
    body = {"name": "agent", "kind": "script", "scopes": ["admin:read"]}
    key = client.post("/api/v1/admin/api-keys", json=body, headers=admin_headers).json()["key"]
    tool = {"Authorization": f"Bearer {key}"}
    assert client.get("/api/v1/software", headers=tool).status_code == 200
    assert client.post("/api/v1/admin/software/sync", headers=tool).status_code == 403
    promote = client.post("/api/v1/admin/software/x/promote", headers=tool)
    assert promote.status_code == 403


def test_sync_endpoint_reports_missing_setup(
    client: TestClient, admin_headers: H, nas: Path
) -> None:
    response = client.post("/api/v1/admin/software/sync", headers=admin_headers)
    assert response.json()["error"]["code"] == "github_token_missing"
    store_token(get_settings(), "ghp_example")
    assert oct(get_settings().github_token_path.stat().st_mode)[-3:] == "600"


def test_health_reports_the_api_version(client: TestClient) -> None:
    assert client.get("/api/v1/health").json()["api_version"] == "2.0"


def test_admin_page_promotes_and_syncs(client: TestClient, admin_headers: H, nas: Path) -> None:
    github = FakeGitHub()
    github.add(LAUNCHER, "0.5.0", b"one")
    _sync(github)
    assert ui_login(client, "admin").status_code == 303
    page = client.get("/admin/software")
    assert page.status_code == 200 and "0.5.0" in page.text
    uuid = client.get("/api/v1/admin/software", headers=admin_headers).json()[0]["uuid"]
    promoted = post_form(client, "/admin/software", f"/admin/software/{uuid}/promote", {})
    assert "Promoted launcher 0.5.0." in promoted.text
    refused = post_form(client, "/admin/software", "/admin/software/sync", {})
    assert refused.status_code == 409 and "set-token" in refused.text
