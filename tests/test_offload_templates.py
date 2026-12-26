"""Offload templates: their rules in every layout, picking one, and editing them."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_asset_types, make_user
from tests.offload_helpers import (
    Setup,
    add_path_template,
    add_template,
    commit,
    copy_rule,
    make_setup,
    override_ocf,
    plan_lines,
    register,
    start_and_upload,
    start_body,
)
from wah_server.models import Role

H = dict[str, str]
RDC = "Footage/B001_C001_0101XX.RDC"
DRIVE = [
    ("Footage/A001_0001.braw", 100),
    (f"{RDC}/B001_C001_0101XX_001.R3D", 100),
    ("Old/Graphics/v1/logo.png", 1),
    ("Old/Graphics/v2/logo.png", 1),
    ("Old/Graphics/v2/notes.txt", 1),
]
SKIP_NOTES = {"match_glob": "**/*.txt", "action": "skip"}
KEEP_GRAPHICS = copy_rule("**/graphics/**", "graphics", keep_subfolders=True)


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    make_asset_types("graphics")
    override_ocf(client, setup, "{project_path}/01_ORIGINALS")
    add_path_template(client, setup, "gfx", "{project_path}/03_GFX", asset_type="graphics")
    return setup


def _template(client: TestClient, setup: Setup, layout: str, rules: list[dict]) -> dict:
    return add_template(client, setup.producer, f"{layout}_kind", layout=layout, rules=rules)


def _plan(client: TestClient, setup: Setup, template: dict, **extra: object) -> dict:
    offload = register(client, setup, DRIVE, template=template["uuid"], **extra)["offload"]
    assert offload["template"] == template["uuid"]
    lines = plan_lines(client, setup, offload["uuid"])
    return {path: (line["asset_type"], line["target"]) for path, line in lines.items()}


@pytest.mark.parametrize(
    ("layout", "logo"),
    [
        ("rules", "03_GFX/Old/Graphics/v1/logo.png"),
        ("sort", "03_GFX/v1/logo.png"),
        ("as_is", "Old/Graphics/v1/logo.png"),
    ],
)
def test_a_template_brings_its_rules_and_layout(
    client: TestClient, setup: Setup, layout: str, logo: str
) -> None:
    template = _template(client, setup, layout, [SKIP_NOTES, KEEP_GRAPHICS])
    plan = _plan(client, setup, template)
    assert plan["Old/Graphics/v1/logo.png"] == ("graphics", logo)
    assert plan["Old/Graphics/v2/notes.txt"][1] is None, "the first matching rule wins"
    assert plan["Footage/A001_0001.braw"][0] == "ocf", "camera files need no rule"


def test_a_sent_layout_beats_the_templates(client: TestClient, setup: Setup) -> None:
    template = _template(client, setup, "sort", [SKIP_NOTES, KEEP_GRAPHICS])
    plan = _plan(client, setup, template, layout="as_is")
    assert plan["Old/Graphics/v1/logo.png"][1] == "Old/Graphics/v1/logo.png"


def test_the_users_tags_and_exclusions_beat_rules(client: TestClient, setup: Setup) -> None:
    template = _template(client, setup, "sort", [SKIP_NOTES, KEEP_GRAPHICS])
    notes = "Old/Graphics/v2/notes.txt"
    tags = {notes: {"asset_type": "graphics"}}
    plan = _plan(client, setup, template, tags=tags, exclude=["Old/Graphics/v1"])
    assert plan[notes] == ("graphics", "03_GFX/notes.txt"), "a tag beats a skip rule"
    assert plan["Old/Graphics/v1/logo.png"][1] is None


def test_a_drives_clips_each_have_their_own_camera_format(client: TestClient, setup: Setup) -> None:
    rules = [{"match_card_format": "red", "action": "skip"}, SKIP_NOTES, KEEP_GRAPHICS]
    plan = _plan(client, setup, _template(client, setup, "sort", rules))
    assert plan[f"{RDC}/B001_C001_0101XX_001.R3D"][1] is None
    assert plan["Footage/A001_0001.braw"][1] == "01_ORIGINALS/A001_0001.braw"


@pytest.mark.parametrize("folder", ["proxy", "shared"])
def test_a_rule_copies_only_into_the_project(client: TestClient, setup: Setup, folder: str) -> None:
    """`proxy` is a render template, `shared` is outside the project folder."""
    add_path_template(client, setup, "shared", "Shared/GFX", asset_type="graphics")
    template = _template(client, setup, "sort", [copy_rule("**", "graphics", folder=folder)])
    offload = start_and_upload(client, setup, DRIVE, template=template["uuid"])
    refused = commit(client, setup, offload["uuid"], DRIVE)
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "path_not_offloadable")


def test_changing_the_template_before_the_commit(client: TestClient, setup: Setup) -> None:
    sort = _template(client, setup, "sort", [SKIP_NOTES, KEEP_GRAPHICS])
    offload = start_and_upload(client, setup, DRIVE, template=None)
    url = f"/api/v1/offloads/{offload['uuid']}"
    assert commit(client, setup, offload["uuid"], DRIVE).json()["error"]["code"] == "untagged_files"
    patched = client.patch(url, json={"template": sort["uuid"]}, headers=setup.assistant).json()
    assert (patched["template"], patched["layout"]) == (sort["uuid"], "sort")
    assert commit(client, setup, offload["uuid"], DRIVE).status_code == 200


def test_only_usable_templates_can_be_picked(client: TestClient, setup: Setup) -> None:
    def start(template: str) -> tuple[int, str]:
        body = start_body(setup, DRIVE, template=template)
        refused = client.post("/api/v1/offloads", json=body, headers=setup.assistant)
        return refused.status_code, refused.json()["error"]["code"]

    other = client.post(
        "/api/v1/projects", json={"code": "WAH-8", "name": "Eight"}, headers=setup.producer
    ).json()
    theirs = client.post(
        f"/api/v1/projects/{other['uuid']}/offload-templates",
        json={"key": "theirs", "label": "Theirs"},
        headers=setup.producer,
    ).json()
    assert start(theirs["uuid"]) == (422, "wrong_project")
    url = f"/api/v1/offload-templates/{setup.template['uuid']}/archive"
    assert client.post(url, headers=setup.producer).json()["archived_at"] is not None
    assert start(setup.template["uuid"]) == (409, "template_archived")


def test_a_projects_own_templates_are_listed_first(client: TestClient, setup: Setup) -> None:
    url = f"/api/v1/projects/{setup.project['uuid']}/offload-templates"
    own = {"key": "zz_own", "label": "Own"}
    assert client.post(url, json=own, headers=setup.producer).status_code == 201
    listed = client.get(url, headers=setup.assistant).json()
    assert [t["key"] for t in listed] == ["zz_own", "camera_card"]
    taken = client.post(url, json=own, headers=setup.producer)
    assert (taken.status_code, taken.json()["error"]["code"]) == (409, "template_key_taken")


def test_editing_needs_the_right_role_and_version(client: TestClient, setup: Setup) -> None:
    url = f"/api/v1/offload-templates/{setup.template['uuid']}"
    body = {"destinations": ["NAS"], "verify_mode": "paranoid"}
    assert client.patch(url, json=body, headers=setup.assistant).status_code == 403
    make_user("vic", Role.VIEWER)
    viewer = login(client, "vic")
    assert client.get("/api/v1/offload-templates", headers=viewer).status_code == 200
    stale = client.patch(url, json=body, headers={**setup.producer, "If-Match": "99"})
    assert stale.status_code in {409, 412}
    saved = client.patch(url, json=body, headers=setup.producer).json()
    assert saved["destinations"] == ["NAS"]
    assert saved["rules"] == setup.template["rules"], "what isn't sent stays"


@pytest.mark.parametrize(
    ("rule", "status"),
    [
        ({"action": "skip"}, 422),  # matches nothing
        ({"match_glob": "/x", "action": "skip"}, 422),
        ({"match_glob": "**", "action": "copy"}, 422),  # no asset type
        ({"match_glob": "**", "action": "skip", "asset_type": "ocf"}, 422),
        (copy_rule("**", "nope"), 404),
        (copy_rule("**", folder="nope"), 404),
    ],
)
def test_wrong_rules_are_refused(client: TestClient, setup: Setup, rule: dict, status: int) -> None:
    body = {"key": "wrong", "label": "Wrong", "rules": [rule]}
    refused = client.post("/api/v1/offload-templates", json=body, headers=setup.producer)
    assert refused.status_code == status, refused.text
