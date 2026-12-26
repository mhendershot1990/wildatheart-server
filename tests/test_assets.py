"""GET /assets: clips, documents, loose files and tool outputs in one list; one asset in full."""

import pytest
from fastapi.testclient import TestClient

from tests.copyd_sim import Copyd
from tests.offload_helpers import Setup, copy_row, make_setup, register, set_steps, tag_row

H = dict[str, str]
FRAMES = [(f"VFX/shot.{n:04}.exr", 10) for n in range(1001, 1005)]
CARD = [("A001_C001.MOV", 1000), *FRAMES, ("notes.xyz", 3), (".DS_Store", 1)]
NAS_FILE = "Projects/WAH-7/Footage/D03/A/A001/A001_C001.MOV"


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    set_steps(client, setup, [tag_row("**", "ocf")], [copy_row("ocf", "ocf")])
    return setup


@pytest.fixture
def offload(client: TestClient, setup: Setup) -> dict:
    copyd = Copyd(client, setup, register(client, setup, CARD)["offload"])
    copyd.accept_and_run()
    sizes = dict(CARD)
    copyd.upload_log(copyd.log_lines(size_of=sizes))
    assert copyd.roll()["status"] == "secured"
    return copyd.offload


def names(client: TestClient, setup: Setup, query: str) -> list[str]:
    response = client.get(f"/api/v1/assets?{query}", headers=setup.assistant)
    assert response.status_code == 200, response.text
    return sorted(a["name"] for a in response.json()["items"])


def add_output(client: TestClient, setup: Setup, path: str) -> dict:
    url = f"/api/v1/projects/{setup.project['uuid']}/assets"
    body = {"asset_type": "proxy", "relative_path": path, "size_bytes": 5}
    return client.post(url, json=body, headers=setup.producer).json()


def test_one_list_with_filters(client: TestClient, setup: Setup, offload: dict) -> None:
    add_output(client, setup, "Proxies/a.mov")
    project = f"project={setup.project['uuid']}"
    everything = ["A001_C001", "Loose files", "a", "notes.xyz", "shot"]
    assert names(client, setup, project) == everything
    assert names(client, setup, "") == everything
    assert names(client, setup, f"offload={offload['uuid']}") == [
        "A001_C001",
        "Loose files",
        "notes.xyz",
        "shot",
    ]
    assert names(client, setup, "asset_type=card_extras") == ["Loose files"]
    assert names(client, setup, "status=written") == ["a"]
    assert len(names(client, setup, "camera=A&project_day=3")) == 4
    assert names(client, setup, "camera=B") == []
    clips = client.get(
        f"/api/v1/projects/{setup.project['uuid']}/clips", headers=setup.assistant
    ).json()["items"]
    assert sorted(c["clip_name"] for c in clips) == ["A001_C001", "shot"], "clips only"


def test_detail_says_where_every_copy_is(client: TestClient, setup: Setup, offload: dict) -> None:
    query = f"/api/v1/assets?offload={offload['uuid']}"
    rows = client.get(query, headers=setup.assistant).json()["items"]
    by_name = {a["name"]: a for a in rows}
    sequence = by_name["shot"]
    assert (sequence["first_frame"], sequence["last_frame"]) == (1001, 1004)
    assert sequence["frame_count"] == 4

    url = f"/api/v1/assets/{by_name['A001_C001']['uuid']}"
    asset = client.get(url, headers=setup.assistant).json()
    assert (asset["status"], asset["camera_label"], asset["session"]) == ("secured", "A", "03")
    files = {f["destination"] or f["place"]: f for f in asset["files"]}
    assert files.keys() == {"card", "NAS", "Shuttle 1"}
    assert files["NAS"]["path"] == NAS_FILE
    assert files["NAS"]["absolute_path"] == f"/Volumes/WAH-RAID/{NAS_FILE}"
    assert files["NAS"]["checksum"] == files["card"]["checksum"]
    assert files["Shuttle 1"]["storage_root_key"] is None
    for name in ("Loose files", "notes.xyz"):
        url = f"/api/v1/clips/{by_name[name]['uuid']}"
        assert client.get(url, headers=setup.assistant).status_code == 404, "not a clip"


def test_a_tool_cannot_take_a_card_files_place(
    client: TestClient, setup: Setup, offload: dict
) -> None:
    taken = add_output(client, setup, "Footage/D03/A/A001/A001_C001.MOV")
    assert taken["error"]["code"] == "asset_path_taken"


def test_only_tool_outputs_change_status_by_hand(
    client: TestClient, setup: Setup, offload: dict
) -> None:
    query = f"/api/v1/assets?offload={offload['uuid']}"
    clip = client.get(query, headers=setup.assistant).json()["items"][0]
    url = f"/api/v1/assets/{clip['uuid']}"
    refused = client.patch(url, json={"status": "deleted"}, headers=setup.producer)
    assert refused.json()["error"]["code"] == "illegal_transition"


def test_clips_follow_their_card_day_and_camera(
    client: TestClient, setup: Setup, offload: dict
) -> None:
    project_url = f"/api/v1/projects/{setup.project['uuid']}"
    version = client.get(project_url, headers=setup.producer).json()["version"]
    clip = client.get(f"{project_url}/clips", headers=setup.assistant).json()["items"][0]
    edit = {"camera_serial": "BY-HAND"}
    client.patch(f"/api/v1/clips/{clip['uuid']}", json=edit, headers=setup.producer)

    day_url = f"/api/v1/shoot-days/{setup.day['uuid']}"
    client.patch(day_url, json={"day_number": 4, "label": "S04"}, headers=setup.producer)
    camera_url = f"/api/v1/cameras/{setup.camera['uuid']}"
    change = {"label": "B", "make": "RED", "serial": "123"}
    client.patch(camera_url, json=change, headers=setup.producer)

    asset = client.get(f"/api/v1/assets/{clip['uuid']}", headers=setup.assistant).json()
    assert (asset["project_day"], asset["session"]) == (4, "S04")
    assert (asset["camera_label"], asset["camera_make"]) == ("B", "RED")
    assert asset["camera_serial"] == "BY-HAND"
    roll = client.get(f"/api/v1/rolls/{offload['uuid']}", headers=setup.assistant).json()
    assert roll["camera_uuid"] == setup.camera["uuid"]
    assert roll["shoot_day_uuid"] == setup.day["uuid"]

    url = f"/api/v1/rolls/{offload['uuid']}"
    client.patch(url, json={"shoot_day_uuid": None}, headers=setup.assistant)
    asset = client.get(f"/api/v1/assets/{clip['uuid']}", headers=setup.assistant).json()
    assert asset["project_day"] is None
    after = client.get(project_url, headers=setup.producer).json()["version"]
    assert after == version, "editing the lists doesn't get in the way of editing the project"
