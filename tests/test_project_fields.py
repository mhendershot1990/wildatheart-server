"""Admin-defined project fields, their values, and the template variables they make."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.offload_helpers import make_setup, register
from wah_server.models import Role

H = dict[str, str]
FIELDS = "/api/v1/project-fields"


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    return login(client, "pat")


def add_field(client: TestClient, headers: H, **body: object) -> dict:
    response = client.post(FIELDS, json={"label": str(body["key"]), **body}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def add_option(client: TestClient, headers: H, field: dict, value: str, **extra: object) -> dict:
    body = {"value": value, "label": value.title(), **extra}
    response = client.post(f"{FIELDS}/{field['uuid']}/options", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def program(client: TestClient, producer: H) -> dict:
    """A choice field whose options carry a `category` attribute, plus three more fields."""
    field = add_field(client, producer, key="program", field_type="choice", required=True)
    add_option(client, producer, field, "CAP", attributes={"category": "02_PODCASTS"})
    add_option(client, producer, field, "WAHR", attributes={"category": "01_EVENTS"})
    add_field(client, producer, key="publish_date", field_type="date")
    add_field(client, producer, key="episode", field_type="number")
    add_field(client, producer, key="short_title", field_type="text", pattern="[A-Za-z0-9-]+")
    return field


def create_project(client: TestClient, headers: H, code: str = "EP1", **fields: object):
    body = {"code": code, "name": "Episode One", "fields": fields}
    return client.post("/api/v1/projects", json=body, headers=headers)


@pytest.mark.parametrize(
    "body",
    [
        {"key": "day", "field_type": "text"},  # a built-in variable
        {"key": "Bad", "field_type": "text"},
        {"key": "ok_key", "field_type": "number", "pattern": "x+"},  # text only
        {"key": "ok_key", "field_type": "text", "pattern": "(unclosed"},
        {"key": "ok_key", "field_type": "colour"},
    ],
)
def test_invalid_field_definitions(client: TestClient, producer: H, body: dict) -> None:
    response = client.post(FIELDS, json={"label": "x", **body}, headers=producer)
    assert response.status_code == 422, response.text


def test_options_belong_to_choice_fields(client: TestClient, producer: H, program: dict) -> None:
    text_field = add_field(client, producer, key="note", field_type="text")
    url = f"{FIELDS}/{text_field['uuid']}/options"
    wrong = client.post(url, json={"value": "A", "label": "A"}, headers=producer)
    assert wrong.json()["error"]["code"] == "not_a_choice_field"
    url = f"{FIELDS}/{program['uuid']}/options"
    again = client.post(url, json={"value": "CAP", "label": "x"}, headers=producer)
    assert again.json()["error"]["code"] == "option_value_taken"
    for attributes in ({"label": "x"}, {"path": "a/b"}, {"Bad Key": "x"}):
        bad = {"value": "NEW", "label": "x", "attributes": attributes}
        assert client.post(url, json=bad, headers=producer).status_code == 422
    listed = {f["key"]: f for f in client.get(FIELDS, headers=producer).json()}
    assert [o["value"] for o in listed["program"]["options"]] == ["CAP", "WAHR"]
    assert list(listed) == ["episode", "note", "program", "publish_date", "short_title"]


def test_values_are_validated_and_stored_canonically(
    client: TestClient, producer: H, program: dict
) -> None:
    missing = create_project(client, producer)
    assert missing.json()["error"]["code"] == "field_required"
    assert missing.json()["error"]["details"]["missing"] == ["program"]
    for bad in (
        {"program": "NOPE"},
        {"program": "CAP", "publish_date": "31/01/2026"},
        {"program": "CAP", "episode": "three"},
        {"program": "CAP", "short_title": "Has Spaces"},
        {"program": "CAP", "short_title": 5},
    ):
        response = create_project(client, producer, **bad)
        assert response.json()["error"]["code"] == "invalid_field_value", bad
    unknown = create_project(client, producer, program="CAP", colour="red")
    assert unknown.json()["error"]["code"] == "unknown_field"

    created = create_project(
        client, producer, program="CAP", publish_date="2026-03-01", episode=7.0
    ).json()
    assert created["fields"] == {"episode": "7", "program": "CAP", "publish_date": "2026-03-01"}


def test_values_are_edited_and_cleared(client: TestClient, producer: H, program: dict) -> None:
    project = create_project(client, producer, program="CAP", episode=3).json()
    url = f"/api/v1/projects/{project['uuid']}"
    edited = client.patch(
        url, json={"fields": {"episode": None, "program": "WAHR"}}, headers=producer
    )
    assert edited.json()["fields"] == {"program": "WAHR"}
    required = client.patch(url, json={"fields": {"program": None}}, headers=producer)
    assert required.json()["error"]["code"] == "field_required"

    fields = client.get(FIELDS, headers=producer).json()
    episode = next(f for f in fields if f["key"] == "episode")
    client.post(f"{FIELDS}/{episode['uuid']}/archive", headers=producer)
    archived = client.patch(url, json={"fields": {"episode": 4}}, headers=producer)
    assert archived.json()["error"]["code"] == "field_archived"


def test_archived_options_cannot_be_chosen(client: TestClient, producer: H, program: dict) -> None:
    fields = {f["key"]: f for f in client.get(FIELDS, headers=producer).json()}
    cap = fields["program"]["options"][0]
    client.post(f"/api/v1/project-field-options/{cap['uuid']}/archive", headers=producer)
    response = create_project(client, producer, program="CAP")
    assert response.json()["error"]["code"] == "invalid_field_value"
    patch = {"attributes": {"category": "09_X"}, "label": "Cap"}
    edited = client.patch(
        f"/api/v1/project-field-options/{cap['uuid']}", json=patch, headers=producer
    )
    assert edited.json()["attributes"] == {"category": "09_X"}


PROFILE = {
    "key": "episode_master",
    "label": "Episode masters",
    "asset_type": "proxy",
    "folder_template": "{program.category}/{program}/{publish_date.year}/{short_title}",
    "filename_template": "{program}_{episode:03}_{publish_date.month}_v{version}.{ext}",
}


def _resolve(client: TestClient, headers: H, project: dict, **variables: object):
    url = f"/api/v1/projects/{project['uuid']}/paths/resolve"
    body = {"profile": "episode_master", "variables": variables}
    return client.post(url, json=body, headers=headers)


def test_fields_and_attributes_fill_templates(
    client: TestClient, producer: H, program: dict
) -> None:
    unknown = {**PROFILE, "key": "bad", "folder_template": "{program.region}"}
    response = client.post("/api/v1/path-profiles", json=unknown, headers=producer)
    assert response.json()["error"]["code"] == "invalid_template"
    assert client.post("/api/v1/path-profiles", json=PROFILE, headers=producer).status_code == 201

    values = {"program": "CAP", "publish_date": "2026-03-01", "episode": 7, "short_title": "Hi"}
    project = create_project(client, producer, **values).json()
    first = _resolve(client, producer, project, ext="mov").json()
    assert first["relative_path"] == "02_PODCASTS/CAP/2026/Hi/CAP_007_03_v001.mov"

    # Changing a value changes new paths only; the reserved asset keeps the one it got.
    patch = {"fields": {"program": "WAHR"}}
    client.patch(f"/api/v1/projects/{project['uuid']}", json=patch, headers=producer)
    second = _resolve(client, producer, project, ext="mov").json()
    assert second["relative_path"].startswith("01_EVENTS/WAHR/")
    asset = client.get(f"/api/v1/assets/{first['asset_uuid']}", headers=producer).json()
    assert asset["relative_path"] == first["relative_path"]

    variables = client.get(f"/api/v1/projects/{project['uuid']}/variables", headers=producer)
    assert variables.json()["program.category"] == "01_EVENTS"
    assert variables.json()["publish_date.month"] == "03"
    assert variables.json()["year"] >= 2026


def test_missing_and_unsafe_field_values(client: TestClient, producer: H, program: dict) -> None:
    client.post("/api/v1/path-profiles", json=PROFILE, headers=producer)
    project = create_project(client, producer, program="CAP").json()
    missing = _resolve(client, producer, project, ext="mov").json()
    assert missing["error"]["code"] == "missing_variables"
    assert missing["error"]["details"]["missing"] == [
        "episode",
        "publish_date.month",
        "publish_date.year",
        "short_title",
    ]

    titled = {**PROFILE, "key": "titled", "folder_template": "{title}", "filename_template": None}
    client.post("/api/v1/path-profiles", json=titled, headers=producer)
    slashed = client.post(
        "/api/v1/projects",
        json={"code": "EP2", "name": "A/B", "fields": {"program": "CAP"}},
        headers=producer,
    ).json()
    url = f"/api/v1/projects/{slashed['uuid']}/paths/resolve"
    unsafe = client.post(url, json={"profile": "titled"}, headers=producer).json()
    assert unsafe["error"]["code"] == "invalid_variable"


def test_offloads_fill_session_and_project_fields(client: TestClient, admin_headers: H) -> None:
    setup = make_setup(client, admin_headers)
    producer = setup.producer
    field = add_field(client, producer, key="show", field_type="choice")
    add_option(client, producer, field, "CAP", attributes={"category": "02_PODCASTS"})
    base = f"/api/v1/projects/{setup.project['uuid']}"
    client.patch(base, json={"fields": {"show": "CAP"}}, headers=producer)
    ocf = {
        "key": "ocf",
        "label": "Originals",
        "asset_type": "ocf",
        "folder_template": "{show.category}/VIDEO/{session}/{camera}",
    }
    assert client.post(f"{base}/path-profiles", json=ocf, headers=producer).status_code == 201
    project = client.get(base, headers=producer).json()
    assert project["destination_template"] == ocf["folder_template"], "kept in step"

    committed = register(client, setup)
    url = f"/api/v1/offloads/{committed['offload']['uuid']}/plan"
    lines = client.get(url, headers=setup.assistant).json()["lines"]
    assert lines[0]["target_folder"] == "02_PODCASTS/VIDEO/03/A", "no label: the day number"

    day_url = f"/api/v1/shoot-days/{setup.day['uuid']}"
    client.patch(day_url, json={"label": "Interview Ana"}, headers=producer)
    again = register(client, setup, reoffload=True)
    url = f"/api/v1/offloads/{again['offload']['uuid']}/plan"
    lines = client.get(url, headers=setup.assistant).json()["lines"]
    assert lines[0]["target_folder"] == "02_PODCASTS/VIDEO/Interview Ana/A"
