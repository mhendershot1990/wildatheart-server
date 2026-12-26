"""Render presets, job recipes, Resolve project references and their pipeline import/export."""

import hashlib
import re
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from tests.conftest import login, make_asset_types, make_user
from tests.ui_helpers import csrf_from, post_form, ui_login
from wah_server.auth.principal import Actor
from wah_server.db.engine import transaction
from wah_server.models import Role
from wah_server.schemas.pipeline import PipelineConfig
from wah_server.services.pipeline_config.export import export_dict
from wah_server.services.pipeline_config.importer import run_import
from wah_server.services.pipeline_config.yaml_io import parse_yaml

H = dict[str, str]
PLAYBOOK = Path(__file__).parents[1] / "examples" / "pipeline" / "wah-playbook-v1.yaml"
PRESET = {
    "key": "proxy_nas",
    "label": "Proxy",
    "resolve_preset_name": "WAH Proxy",
    "asset_type": "proxy",
    "path_template": "proxy",
    "link_as_proxy": True,
}
RECIPE = {
    "key": "ingest_day",
    "label": "Ingest day",
    "steps": [
        {"type": "open_project"},
        {"type": "import"},
        {"type": "sync_audio", "audio_asset_type": "audio_original"},
        {"type": "build_timeline"},
        {"type": "render", "preset": "proxy_nas"},
    ],
}


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    make_asset_types("audio_original")
    return login(client, "pat")


def test_preset_and_recipe_crud(client: TestClient, producer: H) -> None:
    preset = client.post("/api/v1/render-presets", json=PRESET, headers=producer)
    assert preset.status_code == 201, preset.text
    assert preset.json()["asset_type_key"] == "proxy"
    recipe = client.post("/api/v1/job-recipes", json=RECIPE, headers=producer)
    assert recipe.status_code == 201, recipe.text
    steps = recipe.json()["steps"]
    assert steps[2]["mode"] == "timecode" and steps[2]["audio_sources"] == "all"
    assert steps[3]["name"] == "{session}_{day_date}"
    url = f"/api/v1/job-recipes/{recipe.json()['uuid']}"
    edited = client.patch(url, json={"label": "Day"}, headers={**producer, "If-Match": "1"})
    assert edited.json()["label"] == "Day"
    archived = client.post(
        f"/api/v1/render-presets/{preset.json()['uuid']}/archive", headers=producer
    )
    assert archived.json()["archived_at"] is not None
    again = client.post("/api/v1/job-recipes", json={**RECIPE, "key": "other"}, headers=producer)
    assert again.json()["error"]["code"] == "render_preset_archived"


@pytest.mark.parametrize(
    ("steps", "message"),
    [
        ([{"type": "import"}], "starts with open_project"),
        ([{"type": "open_project"}, {"type": "render", "preset": "p1"}], "needs an import"),
        (
            [
                {"type": "open_project"},
                {"type": "import"},
                {"type": "render", "preset": "p1", "per": "timeline"},
            ],
            "needs a build_timeline",
        ),
        ([{"type": "open_project"}, {"type": "open_project"}], "only once"),
        ([{"type": "open_project"}, {"type": "transcode"}], "does not match any"),
    ],
)
def test_recipe_steps_are_checked(
    client: TestClient, producer: H, steps: list, message: str
) -> None:
    body = {**RECIPE, "steps": steps}
    response = client.post("/api/v1/job-recipes", json=body, headers=producer)
    assert response.status_code == 422
    assert message in response.text


def test_unknown_or_unfit_preset_and_path_are_refused(client: TestClient, producer: H) -> None:
    unknown = client.post("/api/v1/job-recipes", json=RECIPE, headers=producer)
    assert unknown.json()["error"]["code"] == "unknown_render_preset"
    for key, code in (("nope", "unknown_path_template"), ("ocf", "wrong_path_type")):
        body = {**PRESET, "path_template": key}
        refused = client.post("/api/v1/render-presets", json=body, headers=producer)
        assert refused.json()["error"]["code"] == code


def test_preset_file_upload_and_download(client: TestClient, producer: H) -> None:
    viewer_headers = (make_user("vic"), login(client, "vic"))[1]
    preset = client.post("/api/v1/render-presets", json=PRESET, headers=producer).json()
    url = f"/api/v1/render-presets/{preset['uuid']}/file"
    assert client.get(url, headers=producer).status_code == 404
    xml = b"<Preset><Name>WAH Proxy</Name></Preset>"
    headers = {**producer, "Content-Type": "application/xml"}
    stored = client.put(url, params={"filename": "WAH Proxy.xml"}, content=xml, headers=headers)
    assert stored.status_code == 200, stored.text
    assert stored.json()["preset_file_sha256"] == hashlib.sha256(xml).hexdigest()
    download = client.get(url, headers=viewer_headers)
    assert download.content == xml
    assert 'filename="WAH Proxy.xml"' in download.headers["content-disposition"]
    refused = client.put(url, params={"filename": "x.xml"}, content=xml, headers=viewer_headers)
    assert refused.status_code == 403


def _project(client: TestClient, producer: H) -> dict:
    body = {"code": "CAP-1", "name": "Grace"}
    return client.post("/api/v1/projects", json=body, headers=producer).json()


def test_resolve_project_references(client: TestClient, producer: H) -> None:
    project = _project(client, producer)
    url = f"/api/v1/projects/{project['uuid']}/resolve-projects"
    local = {"key": "edit", "label": "Edit", "kind": "local", "db_type": "disk", "db_name": "WAH"}
    first = client.post(url, json=local, headers=producer).json()
    assert first["is_main"] is True, "the first reference is the main one"
    assert first["project_name"] == "{project_code}_{title}"
    cloud = {
        "key": "dailies",
        "label": "Dailies",
        "kind": "cloud",
        "cloud_media_template": "ocf",
        "is_main": True,
    }
    second = client.post(url, json=cloud, headers=producer).json()
    assert second["is_main"] and second["cloud_sync_mode"] == "none"
    listed = client.get(url, headers=producer).json()
    assert [(r["key"], r["is_main"]) for r in listed] == [("dailies", True), ("edit", False)]
    wrong = {**cloud, "key": "xx", "db_name": "WAH"}
    assert client.post(url, json=wrong, headers=producer).status_code == 422
    bad_name = {**local, "key": "yy", "project_name": "{nope}"}
    assert client.post(url, json=bad_name, headers=producer).json()["error"]["code"] == (
        "missing_variables"
    )
    patch = client.patch(
        f"/api/v1/resolve-projects/{first['uuid']}",
        json={"cloud_media_template": "ocf"},
        headers=producer,
    )
    assert patch.status_code == 422, "a local project can't have a cloud media path"


def test_presets_and_recipes_import_and_export(producer: H) -> None:
    config = parse_yaml(PLAYBOOK.read_text(encoding="utf-8"))
    changes = run_import(Actor.system("test"), config, dry_run=False, archive=False)
    assert "create render_preset proxy_lucidlink" in changes
    assert "create job_recipe ingest_day" in changes
    with transaction(write=False) as db:
        exported = export_dict(db)
    assert [p["key"] for p in exported["render_presets"]] == ["proxy_lucidlink"]
    recipe = exported["job_recipes"][0]
    assert [s["type"] for s in recipe["steps"]] == [
        "open_project",
        "import",
        "sync_audio",
        "build_timeline",
        "render",
    ]
    again = run_import(
        Actor.system("test"), parse_yaml(PLAYBOOK.read_text()), dry_run=False, archive=False
    )
    assert again == []
    recipe["steps"][2]["audio_sources"] = "primary"
    changed = run_import(
        Actor.system("test"), parse_yaml_dict(exported), dry_run=False, archive=False
    )
    assert changed == [changed[0]] and changed[0].startswith("update job_recipe ingest_day: steps")


def parse_yaml_dict(data: dict) -> PipelineConfig:
    return parse_yaml(yaml.safe_dump(data))


def _admin_ui(client: TestClient) -> TestClient:
    make_user("root", Role.ADMIN)
    assert ui_login(client, "root").status_code == 303
    return client


def test_admin_pages(client: TestClient, producer: H) -> None:
    project = _project(client, producer)
    admin = _admin_ui(client)
    page = "/admin/render-presets"
    form = {k: str(v) for k, v in PRESET.items() if k != "link_as_proxy"}
    assert "Added proxy_nas." in post_form(admin, page, page, form).text
    found = re.search(r'/admin/render-presets/([0-9a-f-]{36})"', admin.get(page).text)
    assert found is not None
    uuid = found.group(1)
    token = csrf_from(admin.get(f"{page}/{uuid}").text)
    upload = admin.post(
        f"{page}/{uuid}/file",
        data={"csrf_token": token},
        files={"preset_file": ("C:\\Presets\\proxy.xml", b"<Preset/>", "application/xml")},
    )
    assert "Preset file stored." in upload.text and "proxy.xml" in upload.text
    recipes = "/admin/job-recipes"
    steps = "- type: open_project\n- type: import\n- type: render\n  preset: proxy_nas\n"
    added = post_form(admin, recipes, recipes, {"key": "proxies", "label": "P", "steps": steps})
    assert "Added proxies." in added.text
    bad = post_form(
        admin, recipes, recipes, {"key": "bad", "label": "B", "steps": "- type: import"}
    )
    assert "starts with open_project" in bad.text
    references = "/admin/resolve-projects"
    form = {"project": project["uuid"], "key": "edit", "label": "Edit", "kind": "local"}
    form |= {"db_type": "disk", "db_name": "WAH", "project_name": "{project_code}"}
    assert "Added edit." in post_form(admin, references, references, form).text
