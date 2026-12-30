"""POST /projects/{uuid}/copy-plan/preview: the plan and its missing values, unsaved."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.offload_helpers import (
    RED_CARD,
    Setup,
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


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    return make_setup(client, admin_headers)


def _preview(client: TestClient, setup: Setup, **body: object) -> dict:
    """With the setup's workflow, unless it is an offload's own."""
    url = f"/api/v1/projects/{setup.project['uuid']}/copy-plan/preview"
    if "offload" not in body:
        body["jobs"] = [{"workflow": setup.workflow["uuid"]}]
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
    assert folders == {("copy", None), ("skip", None)}, "the folder can't be filled yet"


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
        roll_name="A001",
        camera_uuid=setup.camera["uuid"],
        shoot_day_uuid=setup.day["uuid"],
        exclude=["DCIM"],
    )
    assert preview["ready"] is True
    assert preview["missing_variables"] == []
    assert (preview["card_format"], preview["clip_count"], preview["file_count"]) == ("red", 3, 6)
    assert preview["files_by_plan_state"] == {"planned": 4, "not_planned": 2}
    by_type = {(f["asset_type"], f["source"]): f for f in preview["folders"]}
    assert by_type["ocf", "automatic"] == {
        "action": "copy",
        "asset_type": "ocf",
        "path_template": "ocf",
        "location": "NAS",
        "on_drive": False,
        "workflow": setup.workflow["uuid"],
        "source": "automatic",
        "target_folder": "Projects/WAH-7/01_ORIGINALS/A/03/A001",
        "file_count": 2,
        "bytes": 2000,
    }
    assert by_type["ocf_sidecar", "automatic"]["file_count"] == 1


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
    assert again.json()["error"]["code"] == "nothing_waiting"


def commit_after_patch(client: TestClient, setup: Setup, uuid: str) -> int:
    body = {"shoot_day_uuid": setup.day["uuid"]}
    client.patch(f"/api/v1/offloads/{uuid}", json=body, headers=setup.assistant)
    return commit(client, setup, uuid, RED_CARD).status_code


def test_preview_reports_conflicts(client: TestClient, setup: Setup) -> None:
    override_ocf(client, setup, "{project_path}/Drives")
    register(client, setup, roll_name="ONE", volume_uuid="V1")
    preview = _preview(client, setup, lines=LINES, roll_name="TWO")
    assert preview["ready"] is False
    assert "NAS/Projects/WAH-7/Drives/SOUND/T001.WAV" in preview["conflicts"]
    reoffload = _preview(client, setup, lines=LINES, roll_name="ONE")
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


def test_every_file_is_listed_with_its_tag_and_paths(client: TestClient, setup: Setup) -> None:
    lines = [*LINES, {"path": "Notes/read_me.pages", "size": 5}]
    files = _preview(client, setup, lines=lines)["files"]
    assert sum(f["file_count"] for f in files) == len(lines)
    copied = {f["asset_type"]: f["path_templates"] for f in files if f["action"] == "copy"}
    assert copied["ocf"] == ["ocf"]
    waiting = next(f for f in files if f["action"] == "wait")
    assert waiting == {
        "action": "wait",
        "asset_type": None,
        "path_templates": [],
        "file_count": 1,
        "paths": ["Notes"],
    }
