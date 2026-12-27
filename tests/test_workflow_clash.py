"""Several copy jobs on one selection: who takes a file, what waits, and adding jobs later."""

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from tests.conftest import make_asset_types
from tests.copyd_sim import Copyd
from tests.offload_helpers import (
    RED_CARD,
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
    tag_row,
)

H = dict[str, str]
CLIP, LOGO, NOTES = "Footage/A001_0001.braw", "Graphics/logo.png", "Docs/notes.pdf"
DRIVE = [(CLIP, 100), (LOGO, 5), (NOTES, 1)]
NAS = "/Volumes/WAH-RAID"
NOTES_BY_HAND = {"Docs": {"asset_type": "documents", "path_templates": ["docs"]}}


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    make_asset_types("graphics", "documents")
    override_ocf(client, setup, "{project_path}/VIDEO")
    add_path_template(client, setup, "gfx", "{project_path}/GFX")
    add_path_template(client, setup, "docs", "{project_path}/DOCS")
    return setup


@pytest.fixture
def footage(client: TestClient, setup: Setup) -> dict:
    only = {"asset_type": "ocf"}
    copies = [copy_row("ocf", "ocf", keep="together")]
    return add_workflow(client, setup.producer, "footage", [], copies, filter=only)


@pytest.fixture
def graphics(client: TestClient, setup: Setup) -> dict:
    only = {"path": "Graphics/**"}
    rows, copies = [tag_row("**", "graphics")], [copy_row("graphics", "gfx", keep="together")]
    return add_workflow(client, setup.producer, "graphics", rows, copies, filter=only)


@pytest.fixture
def everything(client: TestClient, setup: Setup) -> dict:
    """Wants the footage too."""
    rows = [tag_row("Footage/**", "graphics")]
    return add_workflow(client, setup.producer, "everything", rows, [copy_row("graphics", "gfx")])


def _preview(client: TestClient, setup: Setup, **body: object) -> dict:
    if "offload" not in body:
        body["lines"] = [{"path": path, "size": size} for path, size in DRIVE]
    url = f"/api/v1/projects/{setup.project['uuid']}/copy-plan/preview"
    response = client.post(url, json=body, headers=setup.assistant)
    assert response.status_code == 200, response.text
    return response.json()


def _jobs(workflows: list[str]) -> list[dict]:
    return [{"workflow": uuid} for uuid in workflows]


def _add_jobs(client: TestClient, setup: Setup, offload: dict, **body: object) -> Response:
    url = f"/api/v1/offloads/{offload['uuid']}/copy-jobs"
    return client.post(url, json=body, headers=setup.assistant)


def _job_plan(client: TestClient, setup: Setup, job: dict) -> dict[str, str]:
    """The files one job copies, and where to."""
    page = client.get(f"/api/v1/copy-jobs/{job['uuid']}/plan", headers=setup.assistant).json()
    assert len(page["lines"]) == len(DRIVE), "it lists the other jobs' files as skipped"
    return {
        line["path"]: line["targets"][NAS].removeprefix("Projects/WAH-7/")
        for line in page["lines"]
        if line["action"] == "copy"
    }


def test_each_workflow_takes_its_own_files_and_the_rest_waits(
    client: TestClient, setup: Setup, footage: dict, graphics: dict
) -> None:
    preview = _preview(client, setup, jobs=_jobs([footage["uuid"], graphics["uuid"]]))
    assert preview["jobs"] == [
        {"workflow": footage["uuid"], "file_count": 1, "bytes": 100},
        {"workflow": graphics["uuid"], "file_count": 1, "bytes": 5},
    ]
    assert preview["waiting"] == [{"asset_type": None, "paths": ["Docs"]}]
    assert (preview["ready"], preview["clashes"]) == (True, [])

    committed = register(client, setup, DRIVE, jobs=[job_body(footage), job_body(graphics)])
    assert committed["files_by_plan_state"] == {"planned": 2, "waiting": 1}
    offload = committed["offload"]
    assert offload["waiting_file_count"] == 1
    assert [_job_plan(client, setup, job) for job in offload["jobs"]] == [
        {CLIP: "VIDEO/A001_0001.braw"},
        {LOGO: "GFX/logo.png"},
    ]


@pytest.mark.parametrize("winner", [0, 1])
def test_a_clash_is_settled_by_the_user_and_never_by_the_order(
    client: TestClient, setup: Setup, footage: dict, everything: dict, winner: int
) -> None:
    both = [footage, everything]
    tag = {"Footage": {"workflows": [both[winner]["uuid"]]}}
    for picked in (both, both[::-1]):
        uuids = [workflow["uuid"] for workflow in picked]
        preview = _preview(client, setup, jobs=_jobs(uuids))
        [clash] = preview["clashes"]
        assert (preview["ready"], clash["paths"]) == (False, ["Footage"])
        assert sorted(clash["workflows"]) == sorted(uuids)
        settled = _preview(client, setup, jobs=_jobs(uuids), tags=tag)
        taken = {job["workflow"]: job["file_count"] for job in settled["jobs"]}
        assert taken == {w["uuid"]: int(w is both[winner]) for w in both}
        assert settled["clashes"] == []


def test_a_clash_is_refused_until_the_tag_names_a_workflow(
    client: TestClient, setup: Setup, footage: dict, everything: dict
) -> None:
    card = [*DRIVE, ("Footage/A001_0002.braw", 100)]
    jobs = [job_body(everything), job_body(footage)]
    offload = start_and_upload(client, setup, card, jobs=jobs)
    refused = commit(client, setup, offload["uuid"], card)
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "workflow_clash")
    [clash] = refused.json()["error"]["details"]["clashes"]
    assert clash["paths"] == ["Footage"]
    tags = {"Footage": {"workflows": [footage["uuid"]]}, CLIP: {"workflows": [everything["uuid"]]}}
    url = f"/api/v1/offloads/{offload['uuid']}"
    client.patch(url, json={"tags": tags}, headers=setup.assistant)
    assert commit(client, setup, offload["uuid"], card).status_code == 200
    plan = plan_lines(client, setup, offload["uuid"])
    assert plan[CLIP]["target"] == f"GFX/{CLIP}"
    assert plan["Footage/A001_0002.braw"]["target"] == "VIDEO/A001_0002.braw"


def test_a_path_picked_by_hand_stays_in_the_workflows_job(
    client: TestClient, setup: Setup, footage: dict
) -> None:
    tags = {"Footage": {"path_templates": ["docs"]}}
    offload = register(client, setup, DRIVE, jobs=[job_body(footage)], tags=tags)["offload"]
    [job] = offload["jobs"]
    assert _job_plan(client, setup, job) == {CLIP: "DOCS/A001_0001.braw"}


def test_files_placed_by_hand_need_a_hand_job(
    client: TestClient, setup: Setup, footage: dict
) -> None:
    jobs = [job_body(footage)]
    offload = start_and_upload(client, setup, DRIVE, jobs=jobs, tags=NOTES_BY_HAND)
    refused = commit(client, setup, offload["uuid"], DRIVE)
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "hand_job_needed")
    url = f"/api/v1/offloads/{offload['uuid']}"
    client.patch(url, json={"jobs": [*jobs, job_body(None)]}, headers=setup.assistant)
    done = commit(client, setup, offload["uuid"], DRIVE).json()["offload"]
    assert [job["label"] for job in done["jobs"]] == ["footage", "By hand"]
    assert _job_plan(client, setup, done["jobs"][1]) == {NOTES: "DOCS/notes.pdf"}


def test_a_job_that_takes_nothing_is_refused(
    client: TestClient, setup: Setup, footage: dict, graphics: dict
) -> None:
    picked = [footage["uuid"], graphics["uuid"]]
    assert _preview(client, setup, jobs=_jobs(picked), exclude=["Graphics"])["ready"] is False
    jobs = [job_body(footage), job_body(graphics)]
    offload = start_and_upload(client, setup, DRIVE, jobs=jobs, exclude=["Graphics"])
    refused = commit(client, setup, offload["uuid"], DRIVE).json()["error"]
    assert (refused["code"], refused["details"]) == ("empty_copy_job", {"copy_jobs": ["graphics"]})


def test_jobs_added_later_take_only_waiting_files(
    client: TestClient, setup: Setup, footage: dict, graphics: dict
) -> None:
    offload = register(client, setup, DRIVE, jobs=[job_body(footage)])["offload"]
    preview = _preview(client, setup, offload=offload["uuid"], jobs=_jobs([graphics["uuid"]]))
    assert (preview["ready"], preview["file_count"]) == (True, 2), "not the footage"
    assert preview["waiting"] == [{"asset_type": None, "paths": ["Docs"]}]

    # Tags on files that have a job already change nothing.
    tags = {**NOTES_BY_HAND, "Footage": {"path_templates": ["docs"]}}
    jobs = [job_body(graphics), job_body(None)]
    added = _add_jobs(client, setup, offload, jobs=jobs, tags=tags)
    assert added.status_code == 200, added.text
    done = added.json()["offload"]
    assert done["waiting_file_count"] == 0
    assert [_job_plan(client, setup, job) for job in done["jobs"]] == [
        {CLIP: "VIDEO/A001_0001.braw"},
        {LOGO: "GFX/logo.png"},
        {NOTES: "DOCS/notes.pdf"},
    ]
    again = _add_jobs(client, setup, offload, jobs=[job_body(graphics)])
    assert (again.status_code, again.json()["error"]["code"]) == (409, "nothing_waiting")


def test_what_waits_can_be_skipped_without_a_job(
    client: TestClient, setup: Setup, footage: dict
) -> None:
    offload = register(client, setup, DRIVE, jobs=[job_body(footage)])["offload"]
    rest = ["Docs", "Graphics"]
    assert _preview(client, setup, offload=offload["uuid"], jobs=_jobs([]), exclude=rest)["ready"]
    skipped = _add_jobs(client, setup, offload, jobs=[], exclude=rest)
    assert skipped.status_code == 200, skipped.text
    done = skipped.json()["offload"]
    assert (done["waiting_file_count"], len(done["jobs"])) == (0, 1)


def _finish(
    client: TestClient, setup: Setup, offload: dict, job: str, lost: tuple[str, ...] = ()
) -> dict:
    """Run the offload's first copy job; `lost` files never arrive. Returns the roll."""
    copyd = Copyd(client, setup, offload, job=job)
    copyd.accept_and_run()
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    assert copyd.upload_log(copyd.log_lines(skip=lost))[-1] == "reconciled"
    return copyd.roll()


SONY = [f"PRIVATE/M4ROOT/{name}" for name in ("CLIP/C0001.MP4", "MEDIAPRO.XML")]
RED = [f"A001_C001_0101XX.RDC/A001_C001_0101XX_00{n}.R3D" for n in (1, 2)]


@pytest.mark.parametrize("paths", [RED, SONY])
def test_a_half_copied_card_can_be_finished(
    client: TestClient, setup: Setup, footage: dict, graphics: dict, paths: list[str]
) -> None:
    """The second file was lost, and the next attempt first copies the graphics only."""
    sizes = dict(RED_CARD)
    card = [*((path, sizes.get(path, 7)) for path in paths), (LOGO, 7)]
    first = register(client, setup, card, jobs=[job_body(footage)])["offload"]
    _finish(client, setup, first, "JOB-1", lost=(paths[1],))
    second = register(client, setup, card, jobs=[job_body(graphics)], reoffload=True)["offload"]
    assert _finish(client, setup, second, "JOB-2")["status"] != "secured"
    preview = _preview(client, setup, offload=second["uuid"], jobs=_jobs([footage["uuid"]]))
    assert preview["ready"], "the lost file still waits, and footage takes it"
    added = _add_jobs(client, setup, second, jobs=[job_body(footage)])
    assert added.status_code == 200, added.text
    assert plan_lines(client, setup, second["uuid"])[paths[1]]["action"] == "copy"


def test_a_waiting_file_missing_from_the_next_attempt_keeps_the_card_unsafe(
    client: TestClient, setup: Setup, footage: dict
) -> None:
    card = [(CLIP, 7), (NOTES, 7)]
    first = register(client, setup, card, jobs=[job_body(footage)])["offload"]
    assert _finish(client, setup, first, "JOB-1")["status"] == "registered"
    jobs = [job_body(footage)]
    second = register(client, setup, card[:1], jobs=jobs, reoffload=True)["offload"]
    assert _finish(client, setup, second, "JOB-2")["status"] != "secured"


def test_a_safe_waiting_files_copy_is_never_overwritten(client: TestClient, setup: Setup) -> None:
    """Attempt 2 leaves a/ alone; b/ may not take the place of its verified copy."""
    a, b = (
        add_workflow(
            client,
            setup.producer,
            f"only_{folder}",
            [tag_row("**", "graphics")],
            [copy_row("graphics", "gfx", keep="together")],
            filter={"path": f"{folder}/**"},
        )
        for folder in ("a", "b")
    )
    card = [("a/logo.png", 7), ("b/logo.png", 7)]
    first = register(client, setup, card, jobs=[job_body(a)])["offload"]
    _finish(client, setup, first, "JOB-1")
    second = start_and_upload(client, setup, card, jobs=[job_body(b)], reoffload=True)
    refused = commit(client, setup, second["uuid"], card)
    assert refused.status_code == 409, "b/logo.png would replace a/logo.png on the NAS"


@pytest.mark.parametrize("by_hand", [True, False])
def test_the_preview_is_not_ready_when_the_commit_would_refuse(
    client: TestClient, setup: Setup, footage: dict, by_hand: bool
) -> None:
    """Files placed by hand without a hand job, and a hand job without files."""
    jobs = [job_body(footage), *([] if by_hand else [job_body(None)])]
    tags = NOTES_BY_HAND if by_hand else {}
    offload = start_and_upload(client, setup, DRIVE, jobs=jobs, tags=tags)
    assert commit(client, setup, offload["uuid"], DRIVE).status_code == 422
    assert _preview(client, setup, offload=offload["uuid"])["ready"] is False
