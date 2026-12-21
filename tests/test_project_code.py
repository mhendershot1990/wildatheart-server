"""The project code template: New project's suggested code, its checks, admin page, config."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.test_project_fields import add_field, add_option
from tests.ui_helpers import post_form, ui_login
from wah_server.auth.principal import Actor
from wah_server.db.engine import transaction
from wah_server.models import Role
from wah_server.schemas.pipeline import PipelineConfig
from wah_server.services.pipeline_config.export import export_dict
from wah_server.services.pipeline_config.importer import run_import

H = dict[str, str]
SETTING = "/api/v1/settings/project-code-template"
PREVIEW = "/api/v1/projects/folder-preview"
PAGE = "/admin/project-code"
TEMPLATE = "{program}-{year}-{seq:03}"
YEAR = datetime.now(UTC).year


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    headers = login(client, "pat")
    program = add_field(client, headers, key="program", field_type="choice")
    add_option(client, headers, program, "CAP", attributes={"category": "02_PODCASTS"})
    add_option(client, headers, program, "WAHR", attributes={"category": "01_EVENTS"})
    return headers


def _set(client: TestClient, headers: H, template: str | None, version: int | None = None):
    extra = {} if version is None else {"If-Match": str(version)}
    return client.put(SETTING, json={"template": template}, headers={**headers, **extra})


def _suggested(client: TestClient, headers: H, **fields: object) -> str | None:
    response = client.post(PREVIEW, json={"fields": fields}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["suggested_code"]


def _create(client: TestClient, headers: H, code: str, program: str) -> dict:
    body = {"code": code, "name": "Episode", "fields": {"program": program}}
    response = client.post("/api/v1/projects", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_no_template_means_no_suggestion(client: TestClient, producer: H) -> None:
    assert client.get(SETTING, headers=producer).json() == {
        "template": None,
        "sample": None,
        "version": 0,
    }
    assert _suggested(client, producer, program="CAP") is None


def test_suggestion_counts_up_per_prefix_including_archived(
    client: TestClient, producer: H
) -> None:
    saved = _set(client, producer, TEMPLATE).json()
    assert saved == {"template": TEMPLATE, "sample": f"CAP-{YEAR}-001", "version": 1}
    assert _suggested(client, producer, program="CAP") == f"CAP-{YEAR}-001"
    _create(client, producer, f"CAP-{YEAR}-001", "CAP")
    assert _suggested(client, producer, program="CAP") == f"CAP-{YEAR}-002"
    old = _create(client, producer, f"CAP-{YEAR}-007", "CAP")
    archive = f"/api/v1/projects/{old['uuid']}/archive"
    assert client.post(archive, headers=producer).status_code == 200
    _create(client, producer, f"CAP-{YEAR}-007-B", "CAP")  # not the same shape: ignored
    assert _suggested(client, producer, program="CAP") == f"CAP-{YEAR}-008"
    assert _suggested(client, producer, program="WAHR") == f"WAHR-{YEAR}-001"


def test_missing_field_gives_no_suggestion(client: TestClient, producer: H) -> None:
    _set(client, producer, "{program.category}_{seq}")
    assert _suggested(client, producer) is None
    assert _suggested(client, producer, program="WAHR") == "01_EVENTS_1"


@pytest.mark.parametrize(
    ("template", "reason"),
    [
        ("{program}-{year}", "{seq}"),
        ("{seq}-{seq}", "{seq}"),
        ("{nope}-{seq}", "unknown fields: nope"),
        ("{program} {seq}", "gives 'CAP 1'"),
        ("{program}-{seq:x}", "only digits"),
        ("{program}-{seq:q}", "number format"),
    ],
)
def test_invalid_templates_are_refused(
    client: TestClient, producer: H, template: str, reason: str
) -> None:
    response = _set(client, producer, template)
    assert response.status_code == 422, response.text
    assert reason in response.json()["error"]["message"]


def test_clearing_and_stale_versions(client: TestClient, producer: H) -> None:
    assert _set(client, producer, TEMPLATE).json()["version"] == 1
    assert _set(client, producer, "{seq}", version=5).status_code == 409
    assert _set(client, producer, "  ", version=1).json()["template"] is None
    assert _suggested(client, producer, program="CAP") is None


def test_admin_page_previews_then_saves(client: TestClient, producer: H) -> None:
    make_user("root", Role.ADMIN)
    assert ui_login(client, "root").status_code == 303
    assert "No template saved" in client.get(PAGE).text
    data = {"template": TEMPLATE, "version": "0", "intent": "preview"}
    previewed = post_form(client, PAGE, PAGE, data).text
    assert "Preview only" in previewed and f"CAP-{YEAR}-001" in previewed
    assert _suggested(client, producer, program="CAP") is None, "a preview saves nothing"
    saved = post_form(client, PAGE, PAGE, {**data, "intent": "save"}).text
    assert "Saved." in saved and f"CAP-{YEAR}-001" in saved
    refused = post_form(client, PAGE, PAGE, {"template": "{program}", "version": "1"})
    assert refused.status_code == 422 and "{seq}" in refused.text


def test_pipeline_config_round_trip(client: TestClient, producer: H) -> None:
    config = PipelineConfig.model_validate({"settings": {"project_code_template": TEMPLATE}})
    actor = Actor.system("test")
    changes = run_import(actor, config, dry_run=False, archive=False)
    assert changes == [f"update app_setting project_code_template: None → '{TEMPLATE}'"]
    with transaction(write=False) as db:
        exported = export_dict(db)
    assert exported["settings"] == {"project_code_template": TEMPLATE}
    again = PipelineConfig.model_validate(exported)
    assert run_import(actor, again, dry_run=False, archive=False) == []
    assert _suggested(client, producer, program="CAP") == f"CAP-{YEAR}-001"
