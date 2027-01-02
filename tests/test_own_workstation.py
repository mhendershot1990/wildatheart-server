"""A Mac registering and setting itself up (dev-docs/03 This Mac)."""

import pytest
from fastapi.testclient import TestClient

from tests.catalog_helpers import EVENTS, load
from tests.conftest import login, make_user
from tests.ui_helpers import ui_login

H = dict[str, str]
URL = "/api/v1/workstation"
MAC = {"hostname": "bay1.local", "display_name": "Bay 1", "os": "macos"}


@pytest.fixture
def assistant(client: TestClient) -> H:
    make_user("ana", "editor")
    return login(client, "ana")


def _on(headers: H, station: dict) -> H:
    return {**headers, "X-WAH-Workstation": station["uuid"]}


def test_a_new_mac_adds_itself_once(client: TestClient, assistant: H) -> None:
    first = client.post(URL, json=MAC, headers=assistant)
    assert first.status_code == 200, first.text
    station = first.json()
    assert station["uses_launcher"] and station["mounts"] == []
    again = client.post(URL, json=MAC, headers=assistant).json()
    assert again["uuid"] == station["uuid"], "a reinstalled Relay finds its Mac"


def test_a_renamed_mac_frees_its_old_hostname(client: TestClient, assistant: H) -> None:
    old = client.post(URL, json=MAC, headers=assistant).json()
    renamed = {**MAC, "hostname": "edit1.local"}
    assert client.post(URL, json=renamed, headers=_on(assistant, old)).json()["uuid"] == old["uuid"]
    assert client.post(URL, json=MAC, headers=assistant).json()["uuid"] != old["uuid"]


def test_it_sets_its_own_name_and_folders(client: TestClient, assistant: H) -> None:
    station = client.post(URL, json=MAC, headers=assistant).json()
    mine = _on(assistant, station)
    changed = client.patch(URL, json={"display_name": "Cart"}, headers=mine)
    assert changed.json()["display_name"] == "Cart"
    client.put(f"{URL}/mounts/video_server", json={"mount_path": "/V/NAS"}, headers=mine)
    assert client.get(URL, headers=mine).json()["mounts"][0]["mount_path"] == "/V/NAS"
    assert client.delete(f"{URL}/mounts/video_server", headers=mine).status_code == 204
    assert client.get(f"{URL}/mounts", headers=mine).json() == []


@pytest.mark.parametrize(("role", "status"), [("editor", 200), ("viewer", 403)])
def test_who_may_set_up_their_mac(client: TestClient, role: str, status: int) -> None:
    make_user("ed", role)
    assert client.post(URL, json=MAC, headers=login(client, "ed")).status_code == status


def test_the_admin_page_only_shows_its_folders(client: TestClient, admin_headers: H) -> None:
    load(EVENTS)
    station = client.post(URL, json=MAC, headers=admin_headers).json()
    mount = {"mount_path": "/V/NAS"}
    client.put(f"{URL}/mounts/video_server", json=mount, headers=_on(admin_headers, station))
    ui_login(client, "admin")
    page = client.get(f"/admin/workstations/{station['uuid']}").text
    assert "/V/NAS" in page
    assert 'name="mount_path"' not in page
