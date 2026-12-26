"""Codes and keys that end up in paths can change until a project uses them."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from tests.conftest import login, make_user
from tests.test_project_fields import add_field, add_option
from wah_server.db.engine import transaction
from wah_server.models import PathTemplate, Role
from wah_server.services.project_root import project_folder_template

H = dict[str, str]
FIELDS = "/api/v1/project-fields"
TEMPLATE = "{program.category}/{program}/{program:>6}_{program.region}_{programme}"


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    return login(client, "pat")


def _program(client: TestClient, headers: H) -> tuple[dict, dict, dict]:
    field = add_field(client, headers, key="program", field_type="choice", group_key="category")
    group = client.post(
        f"{FIELDS}/{field['uuid']}/groups",
        json={"code": "01_EVENTS", "label": "E"},
        headers=headers,
    ).json()
    option = add_option(client, headers, field, "WAHR", group="01_EVENTS")
    return field, group, option


def _use(client: TestClient, headers: H, program: str) -> None:
    body = {"code": "W-1", "name": "Retreat", "fields": {"program": program}}
    assert client.post("/api/v1/projects", json=body, headers=headers).status_code == 201


def _patch(client: TestClient, headers: H, url: str, body: dict) -> dict:
    return client.patch(f"/api/v1/{url}", json=body, headers=headers).json()


def _set_root_template(template: str) -> None:
    with transaction(write=True) as db:
        path_template = project_folder_template(db)
        db.execute(
            update(PathTemplate)
            .where(PathTemplate.id == path_template.id)
            .values(body={**path_template.body, "folder": template})
        )


def _root_template() -> str:
    with transaction(write=False) as db:
        return project_folder_template(db).folder


def test_codes_change_until_used_then_lock(client: TestClient, producer: H) -> None:
    field, group, option = _program(client, producer)
    assert option["projects_using"] == 0
    renamed = _patch(client, producer, f"project-field-groups/{group['uuid']}", {"code": "01_ev"})
    assert renamed["code"] == "01_ev"
    moved = _patch(client, producer, f"project-field-options/{option['uuid']}", {"value": "wahr"})
    assert (moved["value"], moved["group"]) == ("wahr", "01_ev")

    _use(client, producer, "wahr")
    shown = client.get(FIELDS, headers=producer).json()[0]
    assert shown["projects_using"] == 1
    assert shown["groups"][0]["projects_using"] == 1
    refused = [
        _patch(client, producer, f"project-field-groups/{group['uuid']}", {"code": "X"}),
        _patch(client, producer, f"project-field-options/{option['uuid']}", {"value": "X"}),
        _patch(client, producer, f"project-fields/{field['uuid']}", {"key": "show"}),
        _patch(client, producer, f"project-fields/{field['uuid']}", {"group_key": "kind"}),
    ]
    assert [r["error"]["code"] for r in refused] == ["code_in_use"] * 4
    label = _patch(client, producer, f"project-field-groups/{group['uuid']}", {"label": "Ev"})
    assert label["label"] == "Ev"  # display names always change


def test_renaming_a_key_rewrites_templates(client: TestClient, producer: H) -> None:
    field, _, _ = _program(client, producer)
    _set_root_template(TEMPLATE)
    _patch(client, producer, f"project-fields/{field['uuid']}", {"key": "show"})
    assert _root_template() == "{show.category}/{show}/{show:>6}_{show.region}_{programme}"
    _patch(client, producer, f"project-fields/{field['uuid']}", {"group_key": "kind"})
    assert _root_template() == "{show.kind}/{show}/{show:>6}_{show.region}_{programme}"


def test_taken_and_builtin_names_are_refused(client: TestClient, producer: H) -> None:
    field, group, option = _program(client, producer)
    add_field(client, producer, key="venue", field_type="text")
    client.post(
        f"{FIELDS}/{field['uuid']}/groups", json={"code": "02_P", "label": "P"}, headers=producer
    )
    add_option(client, producer, field, "CAP")
    taken = [
        _patch(client, producer, f"project-fields/{field['uuid']}", {"key": "venue"}),
        _patch(client, producer, f"project-field-groups/{group['uuid']}", {"code": "02_P"}),
        _patch(client, producer, f"project-field-options/{option['uuid']}", {"value": "CAP"}),
    ]
    assert [r["error"]["code"] for r in taken] == [
        "field_key_taken",
        "group_code_taken",
        "option_value_taken",
    ]
    builtin = client.patch(
        f"{FIELDS}/{field['uuid']}", json={"key": "project_code"}, headers=producer
    )
    assert builtin.status_code == 422
