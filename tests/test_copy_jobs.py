"""Several copy jobs on one card: each its own files, log and status (dev-docs/03)."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from tests.copyd_sim import Copyd, digest
from tests.offload_helpers import (
    RED_CARD,
    Setup,
    add_workflow,
    copy_row,
    job_body,
    make_setup,
    register,
    start_body,
    tag_row,
)
from wah_server.db.engine import transaction
from wah_server.db.types import utcnow
from wah_server.models import AssetFile, CopyJob
from wah_server.services.watchdog import run_watchdog

H = dict[str, str]
RED = [path for path, _ in RED_CARD[:3]]
WAV = "SOUND/T001.WAV"
JPG = "DCIM/IMG_0001.JPG"
BY_HAND = {"DCIM": {"asset_type": "ocf", "path_template": "ocf"}}


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    return make_setup(client, admin_headers)


@pytest.fixture
def picture(client: TestClient, setup: Setup) -> dict:
    return takes_only(client, setup, "picture", "**/*.r3d")


@pytest.fixture
def sound(client: TestClient, setup: Setup) -> dict:
    return takes_only(client, setup, "sound", "**/*.wav")


@pytest.fixture
def three(client: TestClient, setup: Setup, picture: dict, sound: dict) -> list[Copyd]:
    """A card with a picture, a sound and a hand job, all registered."""
    bodies = [job_body(picture), job_body(sound), job_body(None)]
    return register_jobs(client, setup, bodies, tags=BY_HAND)


def takes_only(client: TestClient, setup: Setup, key: str, path: str) -> dict:
    rows = [tag_row(path, "ocf")], [copy_row("ocf", "ocf")]
    return add_workflow(client, setup.producer, key, *rows, filter={"path": path})


def register_jobs(
    client: TestClient,
    setup: Setup,
    bodies: list[dict],
    card: list[tuple[str, int]] = RED_CARD,
    **extra: object,
) -> list[Copyd]:
    offload = register(client, setup, card, jobs=bodies, **extra)["offload"]
    attempt = "again-" if extra.get("reoffload") else ""
    return [
        Copyd(client, setup, offload, job=f"{attempt}JOB-{n}", number=n) for n in range(len(bodies))
    ]


def finish(copyd: Copyd) -> None:
    copyd.accept_and_run()
    report(copyd)


def report(copyd: Copyd) -> None:
    """The end of a good run."""
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    assert copyd.upload_log(copyd.log_lines())[-1] == "reconciled"


def fail(copyd: Copyd) -> None:
    """The shuttle drive fails; the NAS copies are good."""
    copyd.accept_and_run()
    ended = copyd.destinations("completed", **{"Shuttle 1": "failed"})
    copyd.event("job.completed", state="failed", destinations=ended)
    copyd.upload_log(copyd.log_lines(failed_labels=("Shuttle 1",), state="failed"))


def act(copyd: Copyd, action: str) -> None:
    body = {} if action == "retry" else None
    url = f"/api/v1/copy-jobs/{copyd.copy_job['uuid']}/{action}"
    response = copyd.client.post(url, json=body, headers=copyd.headers)
    assert response.status_code == 200, response.text


def add_job(copyd: Copyd, workflow: dict, **extra: object) -> Copyd:
    """One more job on the card, for what waits."""
    url = f"/api/v1/offloads/{copyd.offload['uuid']}/copy-jobs"
    body = {"jobs": [job_body(workflow)], **extra}
    response = copyd.client.post(url, json=body, headers=copyd.headers)
    assert response.status_code == 200, response.text
    offload = response.json()["offload"]
    last = len(offload["jobs"]) - 1
    return Copyd(copyd.client, copyd.setup, offload, job=f"ADDED-{last}", number=last)


def cancel_all(copyd: Copyd) -> dict:
    url = f"/api/v1/offloads/{copyd.offload['uuid']}/cancel"
    return copyd.client.post(url, headers=copyd.headers).json()


def job_statuses(copyd: Copyd) -> list[str]:
    return [job["status"] for job in copyd.state()["jobs"]]


def card(copyd: Copyd) -> tuple[str, int]:
    """The card's status and how many of its files wait for a job."""
    return copyd.roll()["status"], copyd.state()["waiting_file_count"]


def copy_statuses() -> dict[str, str]:
    with transaction(write=False) as db:
        files = db.scalars(select(AssetFile).where(AssetFile.source_file_id.is_(None)))
        return {str(f.card_relative_path): str(f.copy_status) for f in files}


def open_issues(copyd: Copyd) -> list[str]:
    url = f"/api/v1/issues?offload={copyd.offload['uuid']}&open=true"
    items = copyd.client.get(url, headers=copyd.headers).json()["items"]
    return [issue["kind"] for issue in items]


def test_each_job_has_its_own_files(three: list[Copyd]) -> None:
    taken = [
        [path for path, line in copyd.plan().items() if line["action"] == "copy"] for copyd in three
    ]
    assert [sorted(paths) for paths in taken] == [sorted(RED), [WAV], [JPG]]
    assert [copyd.copy_job["label"] for copyd in three] == ["picture", "sound", "By hand"]
    assert [copyd.copy_job["planned_file_count"] for copyd in three] == [3, 1, 1]


def test_one_fails_and_is_retried_while_the_others_complete(three: list[Copyd]) -> None:
    picture, sound, by_hand = three
    fail(picture)
    sound.accept_and_run()
    assert job_statuses(picture) == ["failed", "copying", "pending"]
    assert picture.state()["status"] == "copying"
    act(picture, "retry")
    report(sound)
    finish(by_hand)
    assert job_statuses(picture) == ["queued", "completed", "completed"]
    assert card(picture)[0] != "secured"

    picture.event("job.state", state="running")
    report(picture)
    assert picture.state()["status"] == "completed"
    assert card(picture) == ("secured", 0)
    assert open_issues(picture) == []


def test_a_job_added_later_takes_the_waiting_files(
    client: TestClient, setup: Setup, picture: dict, sound: dict
) -> None:
    [first] = register_jobs(client, setup, [job_body(picture)], exclude=["DCIM"])
    finish(first)
    assert first.state()["status"] == "completed"
    assert card(first) == ("registered", 1), "the sound is only on the card"

    added = add_job(first, sound)
    assert card(added) == ("offloading", 0)
    finish(added)
    assert job_statuses(added) == ["completed", "completed"]
    assert card(added) == ("secured", 0)


def test_another_job_takes_a_cancelled_jobs_files(
    client: TestClient, setup: Setup, three: list[Copyd]
) -> None:
    picture, sound, by_hand = three
    finish(picture)
    finish(by_hand)
    sound.accept_and_run()
    act(sound, "cancel")
    assert job_statuses(picture) == ["completed", "canceled", "completed"]
    assert copy_statuses()[WAV] == "waiting"
    assert card(sound) == ("registered", 1)

    other = add_job(sound, setup.workflow)
    finish(other)
    assert card(other) == ("secured", 0)


def test_a_job_cancelled_after_a_retry_gives_its_files_back(three: list[Copyd]) -> None:
    picture = three[0]
    picture.accept_and_run()
    ended = picture.destinations("failed")
    picture.event("job.completed", state="failed", destinations=ended)
    header, *_, summary = picture.log_lines(failed_labels=("NAS", "Shuttle 1"))
    picture.upload_log([header, summary])
    act(picture, "retry")
    act(picture, "cancel")
    assert {copy_statuses()[path] for path in RED} == {"waiting"}


def test_a_pulled_card_no_longer_blocks_once_another_job_copied_it(
    client: TestClient, setup: Setup
) -> None:
    [first] = register_jobs(client, setup, [job_body(setup.workflow)])
    first.accept_and_run()
    first.event("volume.removed", volumePath="/Volumes/A001", role="source")
    act(first, "cancel")
    second = add_job(first, setup.workflow)
    finish(second)
    assert open_issues(second) == []
    assert card(second) == ("secured", 0)


def test_verification_none_copies_but_never_secures(client: TestClient, setup: Setup) -> None:
    [copyd] = register_jobs(client, setup, [job_body(setup.workflow, verify_mode="none")])
    assert copyd.copy_job["copyd_options"]["verifyMode"] == "none"
    finish(copyd)
    assert copyd.state()["status"] == "completed"
    assert {copy_statuses()[path] for path in [*RED, WAV, JPG]} == {"copied"}
    assert open_issues(copyd) == []
    assert card(copyd) == ("registered", 0)

    [verified] = register_jobs(client, setup, [job_body(setup.workflow)], reoffload=True)
    finish(verified)
    assert card(verified) == ("secured", 0)


def test_a_job_that_only_leaves_files_in_place(client: TestClient, setup: Setup) -> None:
    rows = [tag_row("**", "ocf")], [copy_row("ocf")]
    stay = add_workflow(client, setup.producer, "stay", *rows)
    [copyd] = register_jobs(client, setup, [job_body(stay)])
    assert copyd.copy_job["planned_file_count"] == 0
    copyd.event("job.accepted", mode="index", destinations=[])
    copyd.event("job.state", mode="index", state="running")
    assert copyd.state()["status"] == "copying"
    copyd.event("job.completed", mode="index", state="completed", destinations=[])
    header = {"schema": "wah-transfer-log/1", "mode": "index", "state": "completed"}
    lines = [
        {"path": path, "size": size, "state": "done", "source": {"xxh64": digest(path)}}
        for path, size in RED_CARD[:5]
    ]
    copyd.upload_log([header, *lines, {"summary": {"files": 5}}])
    assert copyd.state()["status"] == "completed"
    assert copy_statuses()[WAV] == "indexed"
    assert card(copyd) == ("secured", 0)


def test_a_queued_job_waits_its_turn(three: list[Copyd]) -> None:
    picture, sound, _ = three
    picture.accept_and_run()
    sound.event("job.accepted", mode="offload", destinations=sound.destinations())
    with transaction(write=True) as db:
        quiet = update(CopyJob).where(CopyJob.uuid == sound.copy_job["uuid"])
        db.execute(quiet.values(last_event_at=utcnow() - timedelta(hours=2)))
        assert run_watchdog(db)["stalled"] == 0
        db.execute(update(CopyJob).values(last_event_at=utcnow() - timedelta(hours=2)))
        assert run_watchdog(db)["stalled"] == 1, "only the busy one"
    assert job_statuses(sound)[:2] == ["stalled", "queued"]


def test_an_earlier_attempts_job_is_ignored(
    client: TestClient, setup: Setup, three: list[Copyd]
) -> None:
    for copyd in three:
        finish(copyd)
    late_log = three[0].log_lines()
    again = register_jobs(client, setup, [job_body(setup.workflow)], reoffload=True)[0]
    before = again.state()
    three[0].event("job.state", state="cancelled")
    three[1].event("file.failed", path=WAV, error="late")
    assert set(three[0].upload_log(late_log)) == {"duplicate"}
    assert again.state() == before
    assert open_issues(again) == []


def test_a_file_that_never_got_a_job_keeps_the_card_unsafe(
    client: TestClient, setup: Setup, picture: dict
) -> None:
    [first] = register_jobs(client, setup, [job_body(picture)], exclude=["DCIM"])
    finish(first)
    without_sound = [line for line in RED_CARD if line[0] != WAV]
    [second] = register_jobs(
        client, setup, [job_body(picture)], without_sound, reoffload=True, exclude=["DCIM"]
    )
    finish(second)
    assert copy_statuses()[WAV] == "waiting"
    assert card(second)[0] == "registered", "nobody copied or skipped the sound"


def test_withdrawing_a_skip_brings_the_waiting_file_back(
    client: TestClient, setup: Setup, picture: dict
) -> None:
    [first] = register_jobs(client, setup, [job_body(picture)], exclude=["DCIM"])
    finish(first)
    before = first.state()
    [second] = register_jobs(
        client, setup, [job_body(picture)], reoffload=True, exclude=["DCIM", "SOUND"]
    )
    cancel_all(second)
    assert card(second) == ("registered", 1), "the sound was never copied"
    assert second.state() == before


def test_a_card_cannot_start_over_while_one_of_its_jobs_copies(
    client: TestClient, setup: Setup, three: list[Copyd]
) -> None:
    three[0].accept_and_run()
    with transaction(write=True) as db:
        db.execute(update(CopyJob).values(last_event_at=utcnow() - timedelta(hours=2)))
        run_watchdog(db)
    three[1].accept_and_run()
    assert job_statuses(three[0])[:2] == ["stalled", "copying"]
    body = start_body(setup, RED_CARD, reoffload=True)
    refused = client.post("/api/v1/offloads", json=body, headers=setup.assistant)
    assert refused.status_code == 409, "the second job is still writing"


def test_one_place_under_two_names_is_one_copy(client: TestClient, setup: Setup) -> None:
    for label in ("NAS", "Server"):
        body = job_body(setup.workflow, destinations=[{"label": label, "kind": "nas"}])
        [copyd] = register_jobs(client, setup, [body], reoffload=label == "Server")
        finish(copyd)
    assert card(copyd)[0] == "registered", "both copies are the same files on the NAS"


def test_metadata_of_two_jobs_can_arrive_mixed(three: list[Copyd]) -> None:
    def send(copyd: Copyd, page: int, *lines: dict) -> str:
        url = f"/api/v1/copy-jobs/{copyd.copy_job['uuid']}/clip-metadata"
        body = {"page": page, "lines": list(lines)}
        return copyd.client.post(url, json=body, headers=copyd.headers).json()["result"]

    for copyd in three[:2]:
        header = {"schema": "wah-metadata/1", "jobId": copyd.job, "probedAt": "now"}
        assert send(copyd, 1, header) == "stored"
    ends = [send(copyd, 2, {"summary": {"extracted": 0}}) for copyd in three[:2]]
    assert ends == ["completed", "completed"]


def test_a_failed_log_that_arrives_first_is_not_undone(client: TestClient, setup: Setup) -> None:
    [copyd] = register_jobs(client, setup, [job_body(setup.workflow)])
    ended = copyd.destinations("completed", **{"Shuttle 1": "failed"})
    copyd.upload_log(copyd.log_lines(failed_labels=("Shuttle 1",), state="failed"))
    copyd.event("job.accepted", 5, mode="offload", destinations=copyd.destinations())
    copyd.event("job.state", 4, state="running")
    copyd.event("job.completed", 1, state="failed", destinations=ended)
    assert job_statuses(copyd) == ["failed"]
    assert open_issues(copyd) == ["transfer_failed"]
    act(copyd, "retry")
    finish(copyd)
    assert card(copyd) == ("secured", 0)
