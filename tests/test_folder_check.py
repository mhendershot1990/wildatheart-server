"""Previewing a new project's folder, and checking the share's fixed folder levels."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.test_project_fields import add_field, add_option
from tests.ui_helpers import ui_login
from wah_server.config import get_settings
from wah_server.db.engine import transaction
from wah_server.models import Role
from wah_server.services import folder_check

H = dict[str, str]
TEMPLATE = "{program.category}/{program}/{publish_date.year}/{publish_date}_{program}_{short_title}"
PREVIEW = "/api/v1/projects/folder-preview"


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    headers = login(client, "pat")
    program = add_field(client, headers, key="program", field_type="choice", required=True)
    add_option(client, headers, program, "WAHR", attributes={"category": "01_EVENTS"})
    add_option(client, headers, program, "HCR", attributes={"category": "01_EVENTS"})
    add_option(client, headers, program, "CAP", attributes={"category": "02_PODCASTS"})
    add_field(client, headers, key="publish_date", field_type="date")
    add_field(client, headers, key="short_title", field_type="text", pattern="[A-Za-z0-9-]+")
    path_templates = client.get("/api/v1/path-templates", headers=headers).json()
    root = next(p for p in path_templates if p["key"] == "project_root")
    patch = {"folder": TEMPLATE}
    client.patch(f"/api/v1/path-templates/{root['uuid']}", json=patch, headers=headers)
    return headers


def test_preview_names_the_folder_and_creates_nothing(client: TestClient, producer: H) -> None:
    body = {"code": "W-1", "fields": {"program": "WAHR", "publish_date": "2026-03-14"}}
    partial = client.post(PREVIEW, json=body, headers=producer).json()
    assert partial["root_path"] is None
    assert partial["missing"] == ["short_title"]

    body["fields"]["short_title"] = "Spring-Retreat"
    full = client.post(PREVIEW, json=body, headers=producer).json()
    assert full["root_path"] == "01_EVENTS/WAHR/2026/2026-03-14_WAHR_Spring-Retreat"
    assert full["storage_root"] == "primary"
    assert full["taken"] is False
    assert client.get("/api/v1/projects", headers=producer).json()["items"] == []

    created = client.post("/api/v1/projects", json={**body, "name": "Retreat"}, headers=producer)
    assert created.status_code == 201
    assert client.post(PREVIEW, json=body, headers=producer).json()["taken"] is True


def test_preview_explains_bad_values(client: TestClient, producer: H) -> None:
    body = {"fields": {"program": "NOPE"}}
    answer = client.post(PREVIEW, json=body, headers=producer).json()
    assert answer["root_path"] is None
    assert answer["problem"]


def _share(tmp_path: Path) -> Path:
    nas = tmp_path / "nas"
    for folder in ["01_EVENTS/WAHR/2026", "01_EVENTS/hcr", "06_ASSET LIBRARY", ".snapshots"]:
        (nas / folder).mkdir(parents=True)
    return nas


def test_check_flags_missing_misspelled_and_unused(
    client: TestClient, producer: H, tmp_path: Path
) -> None:
    with transaction(write=False) as db:
        levels = folder_check.fixed_levels(db)
    assert levels.segments == ["{program.category}", "{program}"]
    rows = {r.path: r for r in folder_check.check_folders(levels, _share(tmp_path))}
    assert rows["01_EVENTS"].status == folder_check.OK
    assert rows["01_EVENTS/WAHR"].status == folder_check.OK
    assert rows["01_EVENTS/HCR"].status == folder_check.DIFFERENT
    assert "hcr" in rows["01_EVENTS/HCR"].note
    assert rows["02_PODCASTS"].status == folder_check.MISSING
    assert rows["02_PODCASTS/CAP"].status == folder_check.MISSING
    assert rows["06_ASSET LIBRARY"].status == folder_check.UNUSED
    assert "01_EVENTS/hcr" not in rows, "a near-miss is reported once, as spelled differently"
    assert ".snapshots" not in rows


def test_check_page(
    client: TestClient, producer: H, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_user("root", Role.ADMIN)
    assert ui_login(client, "root").status_code == 303
    assert "WAH_SERVER_MOUNTS" in client.get("/admin/folder-check").text
    monkeypatch.setenv("WAH_SERVER_MOUNTS", json.dumps({"primary": str(_share(tmp_path))}))
    get_settings.cache_clear()
    try:
        page = client.get("/admin/folder-check").text
    finally:
        monkeypatch.delenv("WAH_SERVER_MOUNTS")
        get_settings.cache_clear()
    assert "on disk as “hcr”" in page
    assert "06_ASSET LIBRARY" in page
    assert "spelled differently" in page
