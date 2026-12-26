"""What a send does: steps picked by hand, what each step matches, and the queue's order."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.resolve_helpers import (
    IMPORT,
    OPEN,
    RENDER,
    SYNC,
    ClipSpec,
    Studio,
    add_clip,
    add_roll,
    make_studio,
)
from wah_server.models import Role

H = dict[str, str]
URL = "/api/v1/resolve-jobs"
SELECTED = {"type": "sync_audio", "match": {"asset_type": "audio_original"}}
BY_HAND: dict = {"workflow": None}


@pytest.fixture
def studio(client: TestClient, admin_headers: H) -> Studio:
    made = make_studio(client, admin_headers)
    add_roll(made, "A001", 1, "A")
    add_roll(made, "B001", 1, "B")
    add_roll(made, "SND01", 1, "SND")
    return made


@pytest.fixture
def clips(studio: Studio) -> dict[str, str]:
    specs = [
        ClipSpec("A001", "A1"),
        ClipSpec("B001", "B1"),
        ClipSpec("SND01", "T1", "audio_original"),
        ClipSpec("SND01", "T2", "audio_original"),
    ]
    return {spec.name: add_clip(spec) for spec in specs}


def _uses(studio: Studio, sent: dict) -> dict[str, list[int]]:
    """Clip name → the steps that use it."""
    assert sent["status"] == 201, sent
    url = f"{URL}/{sent['jobs'][0]['uuid']}"
    items = studio.client.get(url, headers=studio.editor).json()["items"]
    return {item["clip_name"]: item["steps"] for item in items}


def test_one_step_can_be_run_by_hand(studio: Studio, clips: dict[str, str]) -> None:
    sent = studio.send(clips=[clips["A1"]], steps=[RENDER], **BY_HAND)
    assert _uses(studio, sent) == {"A1": [2]}
    job = sent["jobs"][0]
    assert [s["type"] for s in job["steps"]] == ["open_project", "import", "render"]
    assert (job["workflow_uuid"], job["workflow_label"]) == (None, None)
    assert studio.send(clips=[clips["A1"]], **BY_HAND)["status"] == 422, "nothing to run"


def test_audio_comes_from_the_selection(studio: Studio, clips: dict[str, str]) -> None:
    video_only = studio.send(clips=[clips["A1"]], steps=[SELECTED], **BY_HAND)
    assert video_only["error"]["code"] == "no_audio_for_sync"
    picked = [clips["A1"], clips["T1"]]
    sent = studio.send(clips=picked, steps=[SELECTED], **BY_HAND)
    assert _uses(studio, sent) == {"A1": [], "T1": [2]}, "T2 wasn't selected"
    day = studio.send(clips=picked, steps=[SYNC], **BY_HAND)
    assert _uses(studio, day) == {"A1": [], "T1": [2], "T2": [2]}
    sound = studio.send(clips=[clips["T1"]], steps=[SELECTED], **BY_HAND)
    assert sound["error"]["code"] == "nothing_to_do"


def test_every_step_matches_its_own_clips(studio: Studio, clips: dict[str, str]) -> None:
    only_a = {**RENDER, "match": {"path": "A1*"}}
    both = [clips["A1"], clips["B1"]]
    sent = studio.send(clips=both, steps=[OPEN, IMPORT, only_a, RENDER], **BY_HAND)
    assert _uses(studio, sent) == {"A1": [2, 3], "B1": [3]}
    imported = studio.send(
        clips=both, steps=[{**IMPORT, "match": {"path": "A1*"}}, RENDER], **BY_HAND
    )
    assert _uses(studio, imported) == {"A1": [2]}
    nothing = studio.send(clips=[clips["B1"]], steps=[only_a], **BY_HAND)
    assert nothing["error"]["code"] == "nothing_to_render"


def test_a_workflow_filters_the_selection(studio: Studio, clips: dict[str, str]) -> None:
    studio.add_workflow("only_a", [OPEN, IMPORT, RENDER], filter={"path": "A1*"})
    both = [clips["A1"], clips["B1"]]
    assert _uses(studio, studio.send(clips=both, workflow="only_a")) == {"A1": [2]}
    changed = studio.send(clips=both, workflow="only_a", steps=[IMPORT])
    assert _uses(studio, changed) == {"A1": []}, "changed steps keep the filter"
    copy = {"type": "copy", "rows": [{"match": {"path": "**"}, "in_place": True}]}
    studio.add_workflow("ingest", [copy])
    wrong = studio.send(clips=both, workflow="ingest")
    assert wrong["error"]["code"] == "wrong_workflow_kind"


def test_the_queue_runs_in_the_order_the_user_sets(studio: Studio, clips: dict[str, str]) -> None:
    client, eve = studio.client, studio.editor
    first, second, third = (
        studio.send(clips=[clips["A1"]], workflow="proxies")["jobs"][0]["uuid"] for _ in range(3)
    )

    def queue() -> list[str]:
        params = {"workstation": studio.station["uuid"]}
        return [j["uuid"] for j in client.get(f"{URL}/queue", params=params, headers=eve).json()]

    assert queue() == [first, second, third]
    moved = client.post(f"{URL}/{third}/move", json={"before": first}, headers=eve)
    assert moved.status_code == 200, moved.text
    assert queue() == [third, first, second]
    client.post(f"{URL}/{third}/move", json={"before": None}, headers=studio.producer)
    assert queue() == [first, second, third]
    make_user("ed", Role.EDITOR)
    ed = login(client, "ed")
    refused = client.post(f"{URL}/{third}/move", json={"before": first}, headers=ed)
    assert refused.status_code == 403, "another editor's job"
    client.post(f"{URL}/{first}/cancel", headers=eve)
    gone = client.post(f"{URL}/{first}/move", json={"before": None}, headers=eve)
    assert gone.json()["error"]["code"] == "job_not_queued"
    assert queue() == [second, third]
