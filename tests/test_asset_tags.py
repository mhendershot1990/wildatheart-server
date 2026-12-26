"""Asset tags: what is automatic, what the user tags, and where tagged files go."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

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
from wah_server.cli import main
from wah_server.db.engine import transaction
from wah_server.models import Asset, AssetFile

H = dict[str, str]
RED_CLIP = "Footage/CamB/B001_C001_0101XX.RDC"
OLD_PROJECT = [
    ("Footage/CamA/A001_0001.braw", 100),
    ("Footage/CamA/A001_0001.sidecar", 1),
    (f"{RED_CLIP}/B001_C001_0101XX_001.R3D", 100),
    (f"{RED_CLIP}/B001_C001_0101XX.RMD", 1),
    ("Audio/Day1/T001.WAV", 10),
    ("Graphics/Logos/v2/logo.png", 5),
    ("Edit/Show.fcpbundle/CurrentVersion.plist", 1),
    ("Edit/Show.fcpbundle/Media/render.mov", 9),
    (".DS_Store", 1),
]
SORT = {
    "template": None,
    "layout": "sort",
    "camera_uuid": None,
    "shoot_day_uuid": None,
    "roll_name": "OLD",
}


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    override_ocf(client, setup, "01_ORIGINALS/{session}/{camera}/{roll}")
    for key, template in (
        ("audio", "02_AUDIO/{session}"),
        ("graphics", "03_GFX"),
        ("projects", "04_PROJECTS"),
    ):
        body = {"key": key, "label": key.title()}
        assert client.post("/api/v1/asset-types", json=body, headers=setup.producer).is_success
        add_path_template(client, setup, key, template, key)
    return setup


def add_path_template(client: TestClient, setup: Setup, key: str, template: str, kind: str) -> None:
    body = {"key": key, "label": key, "asset_type": kind, "folder": template}
    url = f"/api/v1/projects/{setup.project['uuid']}/path-templates"
    response = client.post(url, json=body, headers=setup.producer)
    assert response.status_code == 201, response.text


def project_tags(setup: Setup) -> dict:
    day, camera = setup.day["uuid"], setup.camera["uuid"]
    return {
        "Footage": {"shoot_day_uuid": day, "camera_uuid": camera},
        "Footage/CamB": {"roll": "B001"},
        "Audio": {"asset_type": "audio", "shoot_day_uuid": day},
        "Graphics": {"asset_type": "graphics"},
        "Edit": {"asset_type": "projects"},
    }


def preview(
    client: TestClient, setup: Setup, card: list, expect: int = 200, **values: object
) -> dict:
    url = f"/api/v1/projects/{setup.project['uuid']}/copy-plan/preview"
    body = {"lines": [{"path": p, "size": s} for p, s in card], **values}
    response = client.post(url, json=body, headers=setup.assistant)
    assert response.status_code == expect, response.text
    return response.json()


def types_and_targets(client: TestClient, setup: Setup, offload: dict) -> dict:
    lines = plan_lines(client, setup, offload["uuid"])
    return {path: (line["asset_type"], line["target"]) for path, line in lines.items()}


def assets() -> dict[str, tuple]:
    with transaction(write=False) as db:
        rows = db.execute(select(Asset, AssetFile).join(AssetFile, AssetFile.asset_id == Asset.id))
        return {
            f.card_relative_path or "": (a.name, a.asset_type_key, f.asset_type_key, a.roll)
            for a, f in rows
        }


def test_an_old_project_is_sorted_into_the_template(client: TestClient, setup: Setup) -> None:
    offload = register(client, setup, OLD_PROJECT, **SORT, tags=project_tags(setup))["offload"]
    cam_a, cam_b = "01_ORIGINALS/03/A/Footage", "01_ORIGINALS/03/A/B001/B001_C001_0101XX.RDC"
    assert types_and_targets(client, setup, offload) == {
        "Footage/CamA/A001_0001.braw": ("ocf", f"{cam_a}/A001_0001.braw"),
        "Footage/CamA/A001_0001.sidecar": ("ocf_sidecar", f"{cam_a}/A001_0001.sidecar"),
        f"{RED_CLIP}/B001_C001_0101XX_001.R3D": ("ocf", f"{cam_b}/B001_C001_0101XX_001.R3D"),
        f"{RED_CLIP}/B001_C001_0101XX.RMD": ("ocf_sidecar", f"{cam_b}/B001_C001_0101XX.RMD"),
        "Audio/Day1/T001.WAV": ("audio", "02_AUDIO/03/T001.WAV"),
        "Graphics/Logos/v2/logo.png": ("graphics", "03_GFX/logo.png"),
        "Edit/Show.fcpbundle/CurrentVersion.plist": (
            "projects",
            "04_PROJECTS/Show.fcpbundle/CurrentVersion.plist",
        ),
        "Edit/Show.fcpbundle/Media/render.mov": (
            "projects",
            "04_PROJECTS/Show.fcpbundle/Media/render.mov",
        ),
        ".DS_Store": ("card_extras", None),
    }


def test_regroup_keeps_types_and_rolls(client: TestClient, setup: Setup) -> None:
    offload = register(client, setup, OLD_PROJECT, **SORT, tags=project_tags(setup))["offload"]
    before = assets()
    assert before[f"{RED_CLIP}/B001_C001_0101XX.RMD"][1:] == ("ocf", "ocf_sidecar", "B001")
    assert main(["clips", "regroup", "--roll", offload["uuid"]]) == 0
    assert assets() == before


def test_camera_files_need_no_tag_and_the_rest_does(client: TestClient, setup: Setup) -> None:
    result = preview(client, setup, OLD_PROJECT, layout="sort")
    assert result["untagged"] == ["Audio", "Edit", "Graphics"]
    assert result["ready"] is False
    offload = start_and_upload(client, setup, OLD_PROJECT, **SORT)
    refused = commit(client, setup, offload["uuid"], OLD_PROJECT).json()["error"]
    assert (refused["code"], refused["details"]["count"]) == ("untagged_files", 3)
    skipped = preview(
        client, setup, OLD_PROJECT, layout="sort", exclude=["Audio", "Edit", "Graphics"]
    )
    assert skipped["untagged"] == []


def test_a_tag_beats_a_rule_and_skipping_beats_a_tag(client: TestClient, setup: Setup) -> None:
    tags = {"SOUND": {"asset_type": "audio"}, "DCIM": {"asset_type": "graphics"}}
    offload = register(client, setup, tags=tags, exclude=["DCIM"])["offload"]
    plan = types_and_targets(client, setup, offload)
    assert plan["SOUND/T001.WAV"] == ("audio", "02_AUDIO/03/SOUND/T001.WAV")
    assert plan["DCIM/IMG_0001.JPG"] == ("graphics", None)


def test_the_longest_path_wins_per_detail(client: TestClient, setup: Setup) -> None:
    card = [("Art/a.png", 1), ("Art/Sound/b.wav", 1)]
    day = {"shoot_day_uuid": setup.day["uuid"]}
    tags = {"Art": {"asset_type": "graphics", **day}, "Art/Sound": {"asset_type": "audio"}}
    offload = register(client, setup, card, **SORT, tags=tags)["offload"]
    plan = types_and_targets(client, setup, offload)
    assert plan["Art/Sound/b.wav"] == ("audio", "02_AUDIO/03/b.wav"), "the day is Art's"


def test_a_type_with_two_folders_asks_which(client: TestClient, setup: Setup) -> None:
    add_path_template(client, setup, "logos", "03_LOGOS", "graphics")
    card = [("Art/a.png", 1)]
    tags = {"Art": {"asset_type": "graphics"}}
    result = preview(client, setup, card, layout="sort", tags=tags)
    assert result["ready"] is False
    [needed] = result["folders_needed"]
    assert (needed["asset_type"], needed["paths"]) == ("graphics", ["Art"])
    assert sorted(needed["path_templates"]) == ["graphics", "logos"]
    offload = start_and_upload(client, setup, card, **SORT, tags=tags)
    refused = commit(client, setup, offload["uuid"], card).json()["error"]
    assert refused["code"] == "folder_needed"
    tags = {"Art": {"asset_type": "graphics", "folder": "logos"}}
    assert preview(client, setup, card, layout="sort", tags=tags)["ready"] is True


def test_same_names_clash_until_subfolders_are_kept(client: TestClient, setup: Setup) -> None:
    card = [("Art/v1/Logo.png", 1), ("Art/v2/logo.png", 1)]
    tag = {"asset_type": "graphics"}
    result = preview(client, setup, card, layout="sort", tags={"Art": tag})
    assert (result["ready"], result["conflicts"]) == (False, ["03_GFX/Logo.png"])
    tags = {"Art": {**tag, "keep_subfolders": True}}
    offload = register(client, setup, card, **SORT, tags=tags)["offload"]
    targets = {target for _, target in types_and_targets(client, setup, offload).values()}
    assert targets == {"03_GFX/v1/Logo.png", "03_GFX/v2/logo.png"}


def test_a_missing_value_names_the_folder_it_is_for(client: TestClient, setup: Setup) -> None:
    tags = {"Audio": {"asset_type": "audio"}}
    result = preview(client, setup, [("Audio/a.wav", 1)], layout="sort", tags=tags)
    [missing] = result["missing_variables"]
    assert (missing["name"], missing["paths"]) == ("session", ["Audio"])


@pytest.mark.parametrize(
    ("layout", "tags", "code"),
    [
        ("sort", {"NOPE": {"asset_type": "audio"}}, "unknown_tag_path"),
        ("sort", {"SOUND": {"folder": "nope"}}, "invalid_tag"),
        ("sort", {"SOUND": {"folder": "project_root"}}, "invalid_tag"),
        ("as_is", {"SOUND": {"folder": "audio"}}, "invalid_tag"),
        ("rules", {"SOUND": {"keep_subfolders": True}}, "invalid_tag"),
        ("sort", {"SOUND": {}}, "validation_failed"),
    ],
)
def test_wrong_tags_are_refused(
    client: TestClient, setup: Setup, layout: str, tags: dict, code: str
) -> None:
    refused = preview(client, setup, RED_CARD, 422, layout=layout, tags=tags)
    assert refused["error"]["code"] == code


def test_tags_can_change_until_the_commit(
    client: TestClient, setup: Setup, admin_headers: H
) -> None:
    offload = start_and_upload(client, setup, RED_CARD)
    url = f"/api/v1/offloads/{offload['uuid']}"
    tags = {"SOUND": {"asset_type": "audio"}}
    patched = client.patch(url, json={"tags": tags}, headers=setup.assistant)
    assert patched.status_code == 200, patched.text
    assert patched.json()["tags"]["SOUND"]["asset_type"] == "audio"
    assert commit(client, setup, offload["uuid"], RED_CARD).status_code == 200
    assert types_and_targets(client, setup, offload)["SOUND/T001.WAV"][0] == "audio"
    log = client.get(f"/api/v1/admin/audit?entity_uuid={offload['uuid']}", headers=admin_headers)
    update = next(e for e in log.json()["items"] if e["action"] == "offload.update")
    assert update["after_json"]["tags"] == tags
