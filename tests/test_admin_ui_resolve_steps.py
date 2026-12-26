"""The Resolve steps on a workflow's admin page: add, fill in, order, remove."""

import re

import pytest
from fastapi.testclient import TestClient

from tests.conftest import PASSWORD, login, make_asset_types, make_user
from tests.resolve_helpers import PRESET
from tests.ui_helpers import post_form, ui_login
from wah_server.models import Role

H = dict[str, str]
LIST = "/admin/workflows"


@pytest.fixture
def producer(client: TestClient) -> H:
    make_user("pat", Role.PRODUCER)
    make_asset_types("audio_original")
    assert ui_login(client, "pat", PASSWORD).status_code == 303
    headers = login(client, "pat")
    assert client.post("/api/v1/render-presets", json=PRESET, headers=headers).status_code == 201
    return headers


def _saved(client: TestClient, producer: H) -> dict:
    return client.get("/api/v1/workflows", headers=producer).json()[0]


def _steps(*kinds: str) -> dict[str, str]:
    form = {}
    for i, kind in enumerate(kinds):
        form |= {f"step-{i}-type": kind, f"step-{i}-order": str(i + 1)}
    return form


def test_a_whole_day_is_set_up_from_the_page(client: TestClient, producer: H) -> None:
    post_form(client, LIST, LIST, {"key": "day", "label": "Day"})
    page = f"{LIST}/{_saved(client, producer)['uuid']}"
    named = {"label": "Day", "verify_mode": "verified", "version": "1"}

    form = {**named, **_steps("open_project", "import"), "add": "sync_audio"}
    adding = post_form(client, page, page, form)
    assert re.findall(r'name="step-\d-type" value="(\w+)"', adding.text) == [
        "open_project",
        "import",
        "sync_audio",
    ]
    assert _saved(client, producer)["steps"] == [], "adding a step saves nothing"

    form = {**named, **_steps("open_project", "import", "render", "sync_audio", "build_timeline")}
    form["step-2-order"] = "9"
    form |= {"step-2-preset": "proxy_nas", "step-2-asset_type": "proxy", "step-2-per": "clip"}
    refused = post_form(client, page, page, form)
    assert refused.status_code == 422
    assert "Resolve step 3, Sync audio: say which audio to sync." in refused.text

    form |= {"step-3-match-asset_type": "audio_original", "step-3-audio_from": "same_day"}
    refused = post_form(client, page, page, form)
    assert "Resolve step 5, Render: choose the path template." in refused.text

    form |= {"step-2-path_template": "proxy", "step-2-link_as_proxy": "1"}
    form |= {"step-3-channel": "2", "step-4-bin": "Days"}
    assert "Saved." in post_form(client, page, page, form).text
    saved = _saved(client, producer)
    _, _, sync, timeline, render = saved["steps"]
    assert (saved["kind"], sync["channel"], sync["audio_from"]) == ("resolve", 2, "same_day")
    assert (timeline["bin"], timeline["name"]) == ("Days", "{session}_{day_date}")
    assert (render["preset"], render["link_as_proxy"]) == ("proxy_nas", True)
    assert "<td>Resolve</td>" in client.get(LIST).text

    form |= {"version": str(saved["version"]), "step-3-remove": "1"}
    assert "Saved." in post_form(client, page, page, form).text
    assert len(_saved(client, producer)["steps"]) == 4
