"""Per-offload path profile overrides: precedence, validation, preview, PATCH, commit."""

import pytest
from fastapi.testclient import TestClient

from tests.offload_helpers import (
    RED_CARD,
    Setup,
    commit,
    make_setup,
    override_ocf,
    plan_lines,
    register,
    start_and_upload,
)

H = dict[str, str]
CLIP = "A001_C001_0101XX.RDC"
CLIP_FILE = f"{CLIP}/A001_C001_0101XX_001.R3D"
LINES = [{"path": p, "size": s} for p, s in RED_CARD]
OCF_FOLDER = "01_ORIGINALS/VIDEO/03/A001"


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    override_ocf(client, setup, "01_ORIGINALS/VIDEO/{session}/{roll}")
    add_profile(client, setup, "grade", "05_GRADE/{roll}")
    add_profile(client, setup, "stills", "06_STILLS/{camera}/{roll}", label="Stills")
    return setup


def add_profile(client: TestClient, setup: Setup, key: str, template: str, **extra: str) -> dict:
    body = {
        "key": key,
        "label": key.title(),
        "asset_type": "proxy",
        "folder_template": template,
        **extra,
    }
    url = f"/api/v1/projects/{setup.project['uuid']}/path-profiles"
    response = client.post(url, json=body, headers=setup.producer)
    assert response.status_code == 201, response.text
    return response.json()


def preview(client: TestClient, setup: Setup, expect: int = 200, **body: object) -> dict:
    url = f"/api/v1/projects/{setup.project['uuid']}/copy-rules/preview"
    values = {"lines": LINES, "roll_name": "A001", "shoot_day_uuid": setup.day["uuid"], **body}
    response = client.post(url, json=values, headers=setup.assistant)
    assert response.status_code == expect, response.text
    return response.json()


def error(response: dict) -> dict:
    return response["error"]


def test_override_beats_the_default_and_is_marked(client: TestClient, setup: Setup) -> None:
    result = preview(client, setup, profile_overrides={"SOUND": "grade"})
    by_folder = {f["target_folder"]: f for f in result["folders"] if f["action"] == "copy"}
    assert by_folder["05_GRADE/A001"]["source"] == "override"
    assert by_folder["05_GRADE/A001"]["asset_type"] == "proxy"
    assert by_folder["05_GRADE/A001"]["profile"] == "grade"
    assert by_folder[OCF_FOLDER]["source"] == "default"
    assert result["overrides"] == [
        {
            "path": "SOUND",
            "profile": "grade",
            "target_folder": "05_GRADE/A001",
            "clip_count": 1,
            "file_count": 1,
            "bytes": 500,
        }
    ]
    assert result["ready"] is True


def test_override_beats_a_copy_rule(client: TestClient, setup: Setup) -> None:
    rule = {
        "position": 1,
        "action": "copy",
        "name": "stills",
        "path_profile": "stills",
        "asset_type": "proxy",
        "match_glob": "**/*.jpg",
    }
    url = f"/api/v1/projects/{setup.project['uuid']}/copy-rules"
    assert client.post(url, json=rule, headers=setup.producer).status_code == 201
    base = preview(client, setup, camera_uuid=setup.camera["uuid"])
    assert {f["source"] for f in base["folders"] if f["profile"] == "stills"} == {"rule"}
    result = preview(
        client, setup, camera_uuid=setup.camera["uuid"], profile_overrides={"DCIM": "grade"}
    )
    sources = {f["profile"]: f["source"] for f in result["folders"] if f["action"] == "copy"}
    assert sources == {"ocf": "default", "grade": "override"}


def test_longest_path_wins_and_a_clip_is_covered_by_any_file(
    client: TestClient, setup: Setup
) -> None:
    result = preview(client, setup, profile_overrides={CLIP: "grade", CLIP_FILE: "stills"})
    assert result["overrides"][0]["path"] == CLIP_FILE
    assert result["overrides"][0]["profile"] == "stills"
    assert result["overrides"][0]["file_count"] == 3, "the whole clip follows its one file"
    assert result["overrides"][0]["clip_count"] == 1
    assert [o["path"] for o in result["overrides"]] == [CLIP_FILE]  # CLIP governs nothing


def test_exclusion_beats_override(client: TestClient, setup: Setup) -> None:
    result = preview(client, setup, exclude=[CLIP], profile_overrides={CLIP_FILE: "grade"})
    assert result["overrides"] == []
    assert result["files_by_plan_state"] == {"planned": 3, "not_planned": 3}
    assert all(f["profile"] != "grade" for f in result["folders"])


def test_missing_variables_of_the_chosen_profile_are_reported(
    client: TestClient, setup: Setup
) -> None:
    result = preview(client, setup, profile_overrides={"DCIM": "stills"})  # needs {camera}
    assert result["ready"] is False
    assert [m["name"] for m in result["missing_variables"]] == ["camera"]
    assert result["missing_variables"][0]["profiles"] == ["stills"]
    assert result["overrides"][0]["target_folder"] is None
    fixed = preview(
        client, setup, camera_uuid=setup.camera["uuid"], profile_overrides={"DCIM": "stills"}
    )
    assert fixed["ready"] is True
    assert fixed["overrides"][0]["target_folder"] == "06_STILLS/A/A001"


def test_unknown_override_path(client: TestClient, setup: Setup) -> None:
    refused = preview(client, setup, 422, profile_overrides={"NOPE/x.mov": "grade"})
    assert error(refused)["code"] == "unknown_override_path"
    assert error(refused)["details"]["paths"] == ["NOPE/x.mov"]


def test_invalid_profiles(client: TestClient, setup: Setup) -> None:
    folder_only = {"key": "folders", "label": "F", "folder_template": "09/{roll}"}
    url = f"/api/v1/projects/{setup.project['uuid']}/path-profiles"
    assert client.post(url, json=folder_only, headers=setup.producer).status_code == 201
    resolve_only = add_profile(client, setup, "resolve_out", "07/{roll}", app="resolve")
    old = add_profile(client, setup, "old", "08/{roll}")
    archived = client.post(f"/api/v1/path-profiles/{old['uuid']}/archive", headers=setup.producer)
    assert archived.status_code == 200, archived.text
    assert resolve_only["app"] == "resolve"
    for key in ["nope", "project_root", "folders", "resolve_out", "old"]:
        refused = preview(client, setup, 422, profile_overrides={"SOUND": key})
        assert error(refused)["code"] == "invalid_override_profile", key
        assert error(refused)["details"]["profiles"] == [key]


def test_as_is_layout_refuses_overrides(client: TestClient, setup: Setup) -> None:
    refused = preview(client, setup, 422, layout="as_is", profile_overrides={"SOUND": "grade"})
    assert error(refused)["code"] == "overrides_need_rules_layout"
    body = {"layout": "as_is", "camera_uuid": None, "shoot_day_uuid": None}
    start = {"profile_overrides": {"SOUND": "grade"}, **body}
    offload = start_and_upload(client, setup, RED_CARD, **start | {"profile_overrides": {}})
    url = f"/api/v1/offloads/{offload['uuid']}"
    patched = client.patch(
        url, json={"profile_overrides": {"SOUND": "grade"}}, headers=setup.assistant
    )
    assert error(patched.json())["code"] == "overrides_need_rules_layout"
    started = client.post(
        "/api/v1/offloads",
        json={**_start(setup), **start},
        headers=setup.assistant,
    )
    assert error(started.json())["code"] == "overrides_need_rules_layout"


def _start(setup: Setup) -> dict:
    from tests.offload_helpers import start_body

    return start_body(setup, RED_CARD)


def test_register_with_overrides_puts_files_in_the_override_folder(
    client: TestClient, setup: Setup
) -> None:
    committed = register(client, setup, profile_overrides={"SOUND": "grade", CLIP: "grade"})
    assert committed["offload"]["profile_overrides"] == {"SOUND": "grade", CLIP: "grade"}
    plan = plan_lines(client, setup, committed["offload"]["uuid"])
    assert plan["SOUND/T001.WAV"]["target"] == "05_GRADE/A001/SOUND/T001.WAV"
    assert plan[CLIP_FILE]["target_folder"] == "05_GRADE/A001"
    assert plan[CLIP_FILE]["asset_type"] == "proxy"
    assert plan["DCIM/IMG_0001.JPG"]["target_folder"] == OCF_FOLDER


def test_patch_before_commit_then_commit_and_audit(
    client: TestClient, setup: Setup, admin_headers: H
) -> None:
    offload = start_and_upload(client, setup, RED_CARD)
    assert offload["profile_overrides"] == {}
    url = f"/api/v1/offloads/{offload['uuid']}"
    bad = client.patch(url, json={"profile_overrides": {"SOUND": "nope"}}, headers=setup.assistant)
    assert error(bad.json())["code"] == "invalid_override_profile"
    patched = client.patch(
        url, json={"profile_overrides": {"DCIM": "grade"}}, headers=setup.assistant
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["profile_overrides"] == {"DCIM": "grade"}
    assert commit(client, setup, offload["uuid"], RED_CARD).status_code == 200
    plan = plan_lines(client, setup, offload["uuid"])
    assert plan["DCIM/IMG_0001.JPG"]["target"] == "05_GRADE/A001/DCIM/IMG_0001.JPG"
    audit = client.get(
        f"/api/v1/admin/audit?entity_uuid={offload['uuid']}", headers=admin_headers
    ).json()["items"]
    update = next(e for e in audit if e["action"] == "offload.update")
    assert update["after_json"]["profile_overrides"] == {"DCIM": "grade"}


def test_commit_refuses_an_unknown_override_path(client: TestClient, setup: Setup) -> None:
    offload = start_and_upload(client, setup, RED_CARD, profile_overrides={"NOPE": "grade"})
    refused = commit(client, setup, offload["uuid"], RED_CARD)
    assert error(refused.json())["code"] == "unknown_override_path"


def test_commit_refuses_a_profile_archived_since(client: TestClient, setup: Setup) -> None:
    grade = add_profile(client, setup, "temp", "04/{roll}")
    offload = start_and_upload(client, setup, RED_CARD, profile_overrides={"SOUND": "temp"})
    client.post(f"/api/v1/path-profiles/{grade['uuid']}/archive", headers=setup.producer)
    refused = commit(client, setup, offload["uuid"], RED_CARD)
    assert error(refused.json())["code"] == "invalid_override_profile"
