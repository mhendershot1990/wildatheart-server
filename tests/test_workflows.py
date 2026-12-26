"""Workflows: their steps and filter in a plan, picking one, and editing them."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_asset_types, make_user
from tests.offload_helpers import (
    Setup,
    add_path_template,
    add_workflow,
    commit,
    copy_row,
    job_body,
    make_setup,
    override_ocf,
    plan_lines,
    register,
    start_and_upload,
    start_body,
    steps,
    tag_row,
)
from wah_server.models import Role

H = dict[str, str]
R3D = "Footage/B001_C001_0101XX.RDC/B001_C001_0101XX_001.R3D"
DRIVE = [
    ("Footage/A001_0001.braw", 100),
    (R3D, 100),
    ("Old/Graphics/v1/logo.png", 1),
    ("Old/Graphics/v2/logo.png", 1),
    ("Old/Graphics/v2/notes.txt", 1),
]
TAGS = [tag_row("**/*.txt"), tag_row("**/graphics/**", "graphics")]
OCF = copy_row("ocf", "ocf", keep="together")
GFX = {"match": {"path": "**/graphics/**"}, "path_template": "gfx"}
COPIES = [GFX, OCF]


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    make_asset_types("graphics")
    override_ocf(client, setup, "{project_path}/01_ORIGINALS")
    add_path_template(client, setup, "gfx", "{project_path}/03_GFX")
    return setup


def _plan(client: TestClient, setup: Setup, workflow: dict, **extra: object) -> dict:
    offload = register(client, setup, DRIVE, jobs=[job_body(workflow)], **extra)["offload"]
    assert [job["workflow"] for job in offload["jobs"]] == [workflow["uuid"]]
    lines = plan_lines(client, setup, offload["uuid"])
    return {path: (line["asset_type"], line["target"]) for path, line in lines.items()}


def test_a_workflow_tags_and_places_files(client: TestClient, setup: Setup) -> None:
    plan = _plan(client, setup, add_workflow(client, setup.producer, "drive", TAGS, COPIES))
    assert plan == {
        "Footage/A001_0001.braw": ("ocf", "01_ORIGINALS/A001_0001.braw"),
        R3D: ("ocf", f"01_ORIGINALS/{R3D.removeprefix('Footage/')}"),
        # Kept from the folder the row's path names.
        "Old/Graphics/v1/logo.png": ("graphics", "03_GFX/v1/logo.png"),
        "Old/Graphics/v2/logo.png": ("graphics", "03_GFX/v2/logo.png"),
        "Old/Graphics/v2/notes.txt": (None, None),  # the first matching row wins
    }


def test_files_outside_the_filter_are_left_alone(client: TestClient, setup: Setup) -> None:
    """They are neither tagged nor placed by the workflow; the user does both."""
    everything = [tag_row("**", "graphics")]
    rows = [copy_row("graphics", "gfx"), copy_row("ocf", "gfx")]
    red_only = {"card_format": "red"}
    workflow = add_workflow(client, setup.producer, "red", everything, rows, filter=red_only)
    offload = start_and_upload(client, setup, DRIVE, jobs=[job_body(workflow)])
    url = f"/api/v1/offloads/{offload['uuid']}"
    client.patch(url, json={"copy_rows": [OCF]}, headers=setup.assistant)
    refused = commit(client, setup, offload["uuid"], DRIVE).json()["error"]
    assert (refused["code"], refused["details"]) == ("hand_job_needed", {"count": 1})
    jobs = [job_body(workflow), job_body(None)]
    client.patch(url, json={"jobs": jobs}, headers=setup.assistant)
    committed = commit(client, setup, offload["uuid"], DRIVE).json()
    assert committed["files_by_plan_state"] == {"planned": 2, "waiting": 3}
    plan = plan_lines(client, setup, offload["uuid"])
    assert plan["Footage/A001_0001.braw"]["target"] == "01_ORIGINALS/A001_0001.braw"
    assert (plan[R3D]["asset_type"], plan[R3D]["target"]) == ("graphics", f"03_GFX/{R3D}")


def test_a_drives_clips_each_have_their_own_camera_format(client: TestClient, setup: Setup) -> None:
    tags = [{"match": {"card_format": "red"}, "skip": True}, *TAGS]
    plan = _plan(client, setup, add_workflow(client, setup.producer, "no_red", tags, COPIES))
    assert plan[R3D][1] is None
    assert plan["Footage/A001_0001.braw"][1] == "01_ORIGINALS/A001_0001.braw"


def test_a_row_copies_only_into_the_project(client: TestClient, setup: Setup) -> None:
    add_path_template(client, setup, "shared", "Shared/GFX")
    rows = [{"match": {"path": "**"}, "path_template": "shared"}]
    workflow = add_workflow(client, setup.producer, "outside", TAGS, rows)
    offload = start_and_upload(client, setup, DRIVE, jobs=[job_body(workflow)])
    refused = commit(client, setup, offload["uuid"], DRIVE)
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "path_not_offloadable")


def test_changing_the_workflow_before_the_commit(client: TestClient, setup: Setup) -> None:
    drive = add_workflow(client, setup.producer, "drive", TAGS, COPIES)
    offload = start_and_upload(client, setup, DRIVE, jobs=[job_body(None)])
    url = f"/api/v1/offloads/{offload['uuid']}"
    assert commit(client, setup, offload["uuid"], DRIVE).json()["error"]["code"] == "empty_copy_job"
    jobs = [job_body(drive, verify_mode="none", extra_checksums=["md5"])]
    patched = client.patch(url, json={"jobs": jobs}, headers=setup.assistant).json()
    assert [(j["workflow"], j["verify_mode"]) for j in patched["jobs"]] == [(drive["uuid"], "none")]
    options = {"verifyMode": "none", "hashAlgos": ["xxh64", "md5"]}
    assert patched["jobs"][0]["copyd_options"] == options
    assert commit(client, setup, offload["uuid"], DRIVE).status_code == 200


def test_only_usable_workflows_can_be_picked(client: TestClient, setup: Setup) -> None:
    def start(workflow: dict) -> tuple[int, str]:
        body = start_body(setup, DRIVE, jobs=[job_body(workflow)])
        refused = client.post("/api/v1/offloads", json=body, headers=setup.assistant)
        return refused.status_code, refused.json()["error"]["code"]

    other = client.post(
        "/api/v1/projects", json={"code": "WAH-8", "name": "Eight"}, headers=setup.producer
    ).json()
    theirs = client.post(
        f"/api/v1/projects/{other['uuid']}/workflows",
        json={"key": "theirs", "label": "Theirs", "steps": steps(TAGS, COPIES)},
        headers=setup.producer,
    ).json()
    assert start(theirs) == (422, "wrong_project")
    url = f"/api/v1/workflows/{setup.workflow['uuid']}/archive"
    assert client.post(url, headers=setup.producer).json()["archived_at"] is not None
    assert start(setup.workflow) == (409, "workflow_archived")


def test_a_projects_own_workflows_are_listed_first(client: TestClient, setup: Setup) -> None:
    url = f"/api/v1/projects/{setup.project['uuid']}/workflows"
    own = {"key": "zz_own", "label": "Own", "steps": steps(TAGS, COPIES)}
    assert client.post(url, json=own, headers=setup.producer).status_code == 201
    listed = client.get(url, headers=setup.assistant).json()
    assert [w["key"] for w in listed] == ["zz_own", "camera_card"]
    taken = client.post(url, json=own, headers=setup.producer)
    assert (taken.status_code, taken.json()["error"]["code"]) == (409, "workflow_key_taken")


def test_editing_needs_the_right_role_and_version(client: TestClient, setup: Setup) -> None:
    url = f"/api/v1/workflows/{setup.workflow['uuid']}"
    body = {"destinations": ["NAS"], "verify_mode": "none"}
    assert client.patch(url, json=body, headers=setup.assistant).status_code == 403
    make_user("vic", Role.VIEWER)
    viewer = login(client, "vic")
    assert client.get("/api/v1/workflows", headers=viewer).status_code == 200
    stale = client.patch(url, json=body, headers={**setup.producer, "If-Match": "99"})
    assert stale.status_code in {409, 412}
    saved = client.patch(url, json=body, headers=setup.producer).json()
    assert (saved["destinations"], saved["verify_mode"]) == (["NAS"], "none")
    assert saved["steps"] == setup.workflow["steps"], "what isn't sent stays"


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (steps([{"match": {}, "skip": True}], []), 422),  # matches nothing
        (steps([tag_row("/x")], []), 422),
        (steps([{"match": {"path": "**"}}], []), 422),  # neither a tag nor a skip
        (steps([{**tag_row("**", "ocf"), "skip": True}], []), 422),
        (steps([{"match": {"role": "sidecar"}, "asset_type": "ocf"}], []), 422),  # splits clips
        (steps([], [{"match": {"path": "**"}}]), 422),  # neither a path nor in place
        (list(reversed(steps([], []))), 422),  # copy before tag
        ([{"type": "open_project"}, *steps([], [])], 422),  # Resolve steps come last
        (steps([tag_row("**", "nope")], []), 404),
        (steps([], [copy_row("ocf", "nope")]), 404),
        (steps([], [copy_row("ocf", "proxy")]), 422),  # a render path
    ],
)
def test_wrong_steps_are_refused(
    client: TestClient, setup: Setup, body: list[dict], status: int
) -> None:
    sent = {"key": "wrong", "label": "Wrong", "steps": body}
    refused = client.post("/api/v1/workflows", json=sent, headers=setup.producer)
    assert refused.status_code == status, refused.text
