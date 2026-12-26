"""Groups of a choice field's options (program categories): API, tokens, import, migration."""

from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.test_project_fields import add_field, add_option
from tests.ui_helpers import ui_login
from wah_server.auth.principal import Actor
from wah_server.db.engine import transaction
from wah_server.models import Role
from wah_server.schemas.pipeline import PipelineConfig
from wah_server.services.pipeline_config.export import export_dict
from wah_server.services.pipeline_config.importer import run_import

H = dict[str, str]
FIELDS = "/api/v1/project-fields"
PLAYBOOK = Path(__file__).parents[1] / "examples" / "pipeline" / "wah-playbook-v1.yaml"


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    return login(client, "pat")


def _program(client: TestClient, headers: H) -> dict:
    body = {"key": "program", "field_type": "choice", "group_key": "category"}
    field = add_field(client, headers, **body, group_label="Program category")
    for code, label in (("01_EVENTS", "Events"), ("02_PODCASTS", "Podcasts")):
        made = client.post(
            f"{FIELDS}/{field['uuid']}/groups", json={"code": code, "label": label}, headers=headers
        )
        assert made.status_code == 201, made.text
    return field


def test_options_pick_a_group_and_fill_the_token(client: TestClient, producer: H) -> None:
    field = _program(client, producer)
    wahr = add_option(client, producer, field, "WAHR", group="01_EVENTS")
    assert wahr["group"] == "01_EVENTS"
    shown = client.get(FIELDS, headers=producer).json()[0]
    assert [g["label"] for g in shown["groups"]] == ["Events", "Podcasts"]

    project = client.post(
        "/api/v1/projects",
        json={"code": "W-1", "name": "Retreat", "fields": {"program": "WAHR"}},
        headers=producer,
    ).json()
    variables = client.get(f"/api/v1/projects/{project['uuid']}/variables", headers=producer)
    assert variables.json()["program.category"] == "01_EVENTS"

    moved = client.patch(
        f"/api/v1/project-field-options/{wahr['uuid']}",
        json={"group": "02_PODCASTS"},
        headers=producer,
    )
    assert moved.json()["group"] == "02_PODCASTS"


def test_typos_and_shadowing_are_refused(client: TestClient, producer: H) -> None:
    field = _program(client, producer)
    url = f"{FIELDS}/{field['uuid']}/options"
    typo = client.post(
        url, json={"value": "X", "label": "X", "group": "01_EVENT"}, headers=producer
    )
    assert typo.json()["error"]["code"] == "unknown_group"
    body = {"value": "Y", "label": "Y", "attributes": {"category": "01_EVENTS"}}
    assert client.post(url, json=body, headers=producer).json()["error"]["code"] == (
        "attribute_is_group"
    )


def test_playbook_imports_and_round_trips(client: TestClient) -> None:
    config = PipelineConfig.model_validate(yaml.safe_load(PLAYBOOK.read_text()))
    run_import(Actor.system("test"), config, dry_run=False, archive=False)
    with transaction(write=False) as db:
        exported = export_dict(db)
    program = next(f for f in exported["project_fields"] if f["key"] == "program")
    assert program["group_label"] == "Program category"
    assert {"code": "01_EVENTS", "label": "Events", "sort_order": 1} in program["groups"]
    assert next(o for o in program["options"] if o["value"] == "WAHR")["group"] == "01_EVENTS"
    again = run_import(
        Actor.system("test"),
        PipelineConfig.model_validate(exported),
        dry_run=True,
        archive=False,
    )
    assert again == []


def test_field_page_lists_groups(client: TestClient, producer: H) -> None:
    field = _program(client, producer)
    add_option(client, producer, field, "WAHR", group="01_EVENTS")
    make_user("root", Role.ADMIN)
    assert ui_login(client, "root").status_code == 303
    page = client.get(f"/admin/project-fields/{field['uuid']}").text
    assert "Program category list" in page
    assert "program code" in page.lower()
    assert "Events (01_EVENTS)" in page
