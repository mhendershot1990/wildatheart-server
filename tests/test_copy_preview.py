"""POST /projects/{uuid}/copy-plan/preview: the plan and its missing values, unsaved."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.offload_helpers import (
    RED_CARD,
    Setup,
    add_path_template,
    commit,
    make_setup,
    override_ocf,
    register,
    start_and_upload,
)
from tests.test_project_fields import add_field, add_option
from wah_server.models import Role

H = dict[str, str]
LINES = [{"path": p, "size": s} for p, s in RED_CARD]
TAGS = {"SOUND": {"asset_type": "ocf"}, "DCIM": {"asset_type": "ocf"}}


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    return make_setup(client, admin_headers)


def _preview(client: TestClient, setup: Setup, **body: object) -> dict:
    url = f"/api/v1/projects/{setup.project['uuid']}/copy-plan/preview"
    response = client.post(url, json=body, headers=setup.assistant)
    assert response.status_code == 200, response.text
    return response.json()


def _missing(preview: dict) -> dict[str, dict]:
    return {m["name"]: m for m in preview["missing_variables"]}


def test_session_and_camera_are_listed_with_their_choices(client: TestClient, setup: Setup) -> None:
    override_ocf(client, setup, "{project_path}/01_ORIGINALS/{camera}/{session}/{roll}")
    preview = _preview(client, setup, lines=LINES)
    assert preview["ready"] is False
    missing = _missing(preview)
    assert set(missing) == {"camera", "session", "roll"}
    session = missing["session"]
    assert session["source"] == "shoot_day"
    assert session["path_templates"] == ["ocf"]
    assert session["options"] == [{"value": setup.day["uuid"], "label": "Day 3"}]
    assert missing["camera"]["options"] == [{"value": setup.camera["uuid"], "label": "A"}]
    assert missing["roll"] == {
        "name": "roll",
        "label": "Roll name",
        "source": "roll",
        "path_templates": ["ocf"],
        "field": None,
        "options": None,
        "paths": [],
    }
    folders = {(f["action"], f["target_folder"]) for f in preview["folders"]}
    assert folders == {("copy", None)}, "the folder can't be filled yet"


def test_project_fields_are_listed(client: TestClient, setup: Setup) -> None:
    show = add_field(client, setup.producer, key="show", field_type="choice")
    add_option(client, setup.producer, show, "CAP", attributes={"category": "02_PODCASTS"})
    add_option(client, setup.producer, show, "MISC")
    override_ocf(client, setup, "{project_path}/{show.category}/{show}/{roll}")
    missing = _missing(_preview(client, setup, lines=LINES, roll_name="A001"))
    assert set(missing) == {"show", "show.category"}
    category = missing["show.category"]
    assert (category["source"], category["field"]) == ("project_field", "show")
    assert category["label"] == "show (category)"
    assert category["options"] == [{"value": "CAP", "label": "Cap"}], "only options with it"
    assert [o["value"] for o in missing["show"]["options"]] == ["CAP", "MISC"]


def test_all_values_given_means_ready(client: TestClient, setup: Setup) -> None:
    override_ocf(client, setup, "{project_path}/01_ORIGINALS/{camera}/{session}/{roll}")
    preview = _preview(
        client,
        setup,
        lines=LINES,
        template=setup.template["uuid"],
        roll_name="A001",
        camera_uuid=setup.camera["uuid"],
        shoot_day_uuid=setup.day["uuid"],
        exclude=["DCIM"],
    )
    assert preview["ready"] is True
    assert preview["missing_variables"] == []
    assert (preview["card_format"], preview["clip_count"], preview["file_count"]) == ("red", 3, 6)
    assert preview["files_by_plan_state"] == {"planned": 5, "not_planned": 1}
    by_type = {(f["asset_type"], f["source"]): f for f in preview["folders"]}
    assert by_type["ocf", "automatic"] == {
        "action": "copy",
        "asset_type": "ocf",
        "path_template": "ocf",
        "source": "automatic",
        "target_folder": "01_ORIGINALS/A/03/A001",
        "file_count": 2,
        "bytes": 2000,
    }
    assert by_type["ocf_sidecar", "automatic"]["file_count"] == 1


def test_two_ocf_folders_ask_which(client: TestClient, setup: Setup) -> None:
    add_path_template(client, setup, "bcam", "{project_path}/BCam/{roll}", asset_type="ocf")
    preview = _preview(client, setup, lines=LINES, roll_name="A001")
    assert preview["ready"] is False
    [needed] = preview["folders_needed"]
    assert (needed["asset_type"], sorted(needed["path_templates"])) == ("ocf", ["bcam", "ocf"])


def test_as_is_needs_tags_but_no_values(client: TestClient, setup: Setup) -> None:
    override_ocf(client, setup, "{project_path}/01_ORIGINALS/{camera}/{session}/{roll}")
    preview = _preview(client, setup, lines=LINES, layout="as_is", as_is_folder="Drives/One")
    assert (preview["ready"], preview["untagged"]) == (False, ["DCIM", "SOUND"])
    preview = _preview(
        client, setup, lines=LINES, layout="as_is", as_is_folder="Drives/One", tags=TAGS
    )
    assert preview["ready"] is True
    assert preview["missing_variables"] == []
    targets = {f["target_folder"] for f in preview["folders"] if f["action"] == "copy"}
    assert targets == {"Drives/One"}


def test_preview_of_a_registering_offload(client: TestClient, setup: Setup) -> None:
    override_ocf(client, setup, "{project_path}/01_ORIGINALS/{session}/{roll}")
    offload = start_and_upload(client, setup, RED_CARD, shoot_day_uuid=None)
    preview = _preview(client, setup, offload=offload["uuid"])
    assert (preview["roll_name"], set(_missing(preview))) == ("A001", {"session"})
    proposed = _preview(client, setup, offload=offload["uuid"], shoot_day_uuid=setup.day["uuid"])
    assert proposed["ready"] is True

    refused = commit(client, setup, offload["uuid"], RED_CARD)
    assert refused.status_code == 422
    error = refused.json()["error"]
    assert error["code"] == "missing_variables"
    assert error["details"]["missing"] == ["session"]
    assert error["details"]["variables"][0]["source"] == "shoot_day"
    assert commit(client, setup, offload["uuid"], RED_CARD).status_code == 422, "nothing saved"

    assert commit_after_patch(client, setup, offload["uuid"]) == 200
    again = client.post(
        f"/api/v1/projects/{setup.project['uuid']}/copy-plan/preview",
        json={"offload": offload["uuid"]},
        headers=setup.assistant,
    )
    assert again.json()["error"]["code"] == "offload_already_committed"


def commit_after_patch(client: TestClient, setup: Setup, uuid: str) -> int:
    body = {"shoot_day_uuid": setup.day["uuid"]}
    client.patch(f"/api/v1/offloads/{uuid}", json=body, headers=setup.assistant)
    return commit(client, setup, uuid, RED_CARD).status_code


def test_preview_reports_conflicts(client: TestClient, setup: Setup) -> None:
    register(client, setup, layout="as_is", roll_name="ONE", volume_uuid="V1", tags=TAGS)
    preview = _preview(client, setup, lines=LINES, layout="as_is", roll_name="TWO", tags=TAGS)
    assert preview["ready"] is False
    assert "SOUND/T001.WAV" in preview["conflicts"]
    reoffload = _preview(client, setup, lines=LINES, layout="as_is", roll_name="ONE", tags=TAGS)
    assert reoffload["conflicts"] == [], "a roll's own files are replaced, not a conflict"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"lines": LINES, "offload": "0193"},
        {"lines": LINES, "exclude": ["NOPE"]},
        {"lines": [{"path": "../x", "size": 1}]},
    ],
)
def test_bad_preview_requests(client: TestClient, setup: Setup, body: dict) -> None:
    url = f"/api/v1/projects/{setup.project['uuid']}/copy-plan/preview"
    assert client.post(url, json=body, headers=setup.assistant).status_code == 422


def test_viewers_cannot_preview(client: TestClient, setup: Setup) -> None:
    make_user("vic", Role.VIEWER)
    url = f"/api/v1/projects/{setup.project['uuid']}/copy-plan/preview"
    response = client.post(url, json={"lines": LINES}, headers=login(client, "vic"))
    assert response.status_code == 403
