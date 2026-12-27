"""Asset tags: what is automatic, what the user tags, and where tagged files go."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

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
TAGS = ("ocf", "audio", "graphics", "projects")
# No workflow: the user picks a path for each tag, and keeps only what must stay together.
BY_HAND = {
    "jobs": [job_body(None)],
    "copy_rows": [copy_row(tag, tag, keep="together") for tag in TAGS],
    "camera_uuid": None,
    "shoot_day_uuid": None,
    "roll_name": "OLD",
}


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    setup = make_setup(client, admin_headers)
    override_ocf(client, setup, "{project_path}/01_ORIGINALS/{session}/{camera}/{roll}")
    for key, folder in (
        ("audio", "{project_path}/02_AUDIO/{session}"),
        ("graphics", "{project_path}/03_GFX"),
        ("projects", "{project_path}/04_PROJECTS"),
    ):
        body = {"key": key, "label": key.title()}
        assert client.post("/api/v1/asset-types", json=body, headers=setup.producer).is_success
        add_path_template(client, setup, key, folder)
    return setup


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


def test_an_old_project_is_sorted_by_hand(client: TestClient, setup: Setup) -> None:
    offload = register(client, setup, OLD_PROJECT, **BY_HAND, tags=project_tags(setup))["offload"]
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
    offload = register(client, setup, OLD_PROJECT, **BY_HAND, tags=project_tags(setup))["offload"]
    before = assets()
    assert before[f"{RED_CLIP}/B001_C001_0101XX.RMD"][1:] == ("ocf", "ocf_sidecar", "B001")
    assert main(["clips", "regroup", "--roll", offload["uuid"]]) == 0
    assert assets() == before


def waiting(result: dict) -> dict:
    """A preview's files that no job takes, by tag."""
    return {w["asset_type"]: w["paths"] for w in result["waiting"]}


def test_camera_files_need_no_tag_and_the_rest_waits(client: TestClient, setup: Setup) -> None:
    rest = ["Audio", "Edit", "Graphics"]
    untagged = waiting(preview(client, setup, OLD_PROJECT))
    assert (untagged[None], untagged.keys()) == (rest, {None, "ocf", "ocf_sidecar"})
    footage = {"Footage": project_tags(setup)["Footage"]}  # its day and camera
    offload = register(client, setup, OLD_PROJECT, **BY_HAND, tags=footage)["offload"]
    assert (offload["planned_file_count"], offload["waiting_file_count"]) == (4, 4)
    assert waiting(preview(client, setup, OLD_PROJECT, exclude=[*rest, "Footage"])) == {}


def test_a_tagged_file_needs_a_path(client: TestClient, setup: Setup) -> None:
    card = [("Art/a.png", 1), ("Audio/b.wav", 1)]
    tags = {"Art": {"asset_type": "graphics"}, "Audio": {"asset_type": "audio"}}
    unplaced = [
        {"asset_type": "audio", "paths": ["Audio"]},
        {"asset_type": "graphics", "paths": ["Art"]},
    ]
    assert waiting(preview(client, setup, card, tags=tags)) == {
        "audio": ["Audio"],
        "graphics": ["Art"],
    }, "no job takes them"
    rows = [tag_row("Art/**", "graphics"), tag_row("Audio/**", "audio")]
    workflow = add_workflow(client, setup.producer, "tags_only", rows, [])
    result = preview(client, setup, card, jobs=[{"workflow": workflow["uuid"]}])
    assert (result["ready"], result["unplaced"]) == (False, unplaced)
    offload = start_and_upload(client, setup, card, jobs=[job_body(workflow)])
    refused = commit(client, setup, offload["uuid"], card)
    error = refused.json()["error"]
    assert (refused.status_code, error["code"]) == (422, "path_needed")
    assert error["details"]["unplaced"] == unplaced

    settled = {"copy_rows": [copy_row("graphics")], "exclude": ["Audio"]}  # in place, skipped
    url = f"/api/v1/offloads/{offload['uuid']}"
    assert client.patch(url, json=settled, headers=setup.assistant).status_code == 200
    assert commit(client, setup, offload["uuid"], card).status_code == 200
    actions = {p: line["action"] for p, line in plan_lines(client, setup, offload["uuid"]).items()}
    assert actions == {"Art/a.png": "in_place", "Audio/b.wav": "skip"}


def test_who_decides_what_a_file_is(client: TestClient, setup: Setup) -> None:
    """The user's skip, then the user's tag, then a tag row, then the automatic tag."""
    folders = ("Skipped", "Mine", "Row", "Plain")
    card = [(f"{folder}/{folder}.braw", 1) for folder in folders]
    card += [("Mine/Mine.sidecar", 1), ("Row/Row.sidecar", 1)]  # they get their clip's tag
    rows = [tag_row(f"{folder}/**", "graphics") for folder in folders[:3]]
    copies = [copy_row(tag, tag, keep="together") for tag in TAGS]
    workflow = add_workflow(client, setup.producer, "everything", rows, copies)
    tags = {folder: {"asset_type": "projects"} for folder in folders[:2]}
    offload = register(
        client, setup, card, jobs=[job_body(workflow)], tags=tags, exclude=["Skipped"]
    )
    plan = types_and_targets(client, setup, offload["offload"])
    assert plan == {
        "Skipped/Skipped.braw": ("projects", None),
        "Mine/Mine.braw": ("projects", "04_PROJECTS/Mine.braw"),
        "Mine/Mine.sidecar": ("projects", "04_PROJECTS/Mine.sidecar"),
        "Row/Row.braw": ("graphics", "03_GFX/Row.braw"),
        "Row/Row.sidecar": ("graphics", "03_GFX/Row.sidecar"),
        "Plain/Plain.braw": ("ocf", "01_ORIGINALS/03/A/Plain/Plain.braw"),
    }


def test_a_tag_beats_a_workflows_skip(client: TestClient, setup: Setup) -> None:
    rows = [tag_row("**")]
    copies = [copy_row("graphics", "graphics")]
    workflow = add_workflow(client, setup.producer, "nothing", rows, copies)
    card = [("Art/a.png", 1), ("Art/b.png", 1)]
    tags = {"Art/a.png": {"asset_type": "graphics"}}
    offload = register(client, setup, card, jobs=[job_body(workflow)], tags=tags)["offload"]
    plan = types_and_targets(client, setup, offload)
    assert plan == {"Art/a.png": ("graphics", "03_GFX/Art/a.png"), "Art/b.png": (None, None)}


def test_who_decides_where_a_file_goes(client: TestClient, setup: Setup) -> None:
    """The path picked for the file, then the user's copy rows, then the workflow's."""
    rows = [tag_row("**", "graphics")]
    copies = [copy_row("graphics", "graphics")]
    workflow = add_workflow(client, setup.producer, "graphics", rows, copies)
    card = [("Picked/a.png", 1), ("Left/b.png", 1), ("Moved/c.png", 1), ("d.png", 1)]
    mine = [
        {"match": {"path": "Moved/**"}, "path_templates": ["projects"]},
        {"match": {"path": "Picked/**"}, "in_place": True},
        {"match": {"path": "Left/**"}, "in_place": True},
    ]
    tags = {"Picked": {"path_templates": ["projects"]}}
    offload = register(client, setup, card, jobs=[job_body(workflow)], copy_rows=mine, tags=tags)
    lines = plan_lines(client, setup, offload["offload"]["uuid"])
    assert {path: (line["action"], line["target"]) for path, line in lines.items()} == {
        "Picked/a.png": ("copy", "04_PROJECTS/a.png"),
        "Left/b.png": ("in_place", None),
        "Moved/c.png": ("copy", "04_PROJECTS/c.png"),
        "d.png": ("copy", "03_GFX/d.png"),
    }


def test_the_longest_path_wins_per_detail(client: TestClient, setup: Setup) -> None:
    card = [("Art/a.png", 1), ("Art/Sound/b.wav", 1)]
    day = {"shoot_day_uuid": setup.day["uuid"]}
    tags = {"Art": {"asset_type": "graphics", **day}, "Art/Sound": {"asset_type": "audio"}}
    offload = register(client, setup, card, **BY_HAND, tags=tags)["offload"]
    plan = types_and_targets(client, setup, offload)
    assert plan["Art/Sound/b.wav"] == ("audio", "02_AUDIO/03/b.wav"), "the day is Art's"


def test_same_names_clash_until_folders_are_kept(client: TestClient, setup: Setup) -> None:
    card = [("Art/v1/Logo.png", 1), ("Art/v2/logo.png", 1)]
    tag = {"asset_type": "graphics", "path_templates": ["graphics"]}
    together = {"Art": {**tag, "keep": "together"}}
    result = preview(client, setup, card, tags=together)
    assert (result["ready"], result["conflicts"]) == (False, ["NAS/Projects/WAH-7/03_GFX/Logo.png"])
    by_hand = {**BY_HAND, "copy_rows": []}
    offload = start_and_upload(client, setup, card, **by_hand, tags=together)
    refused = commit(client, setup, offload["uuid"], card)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "plan_target_conflict")
    url = f"/api/v1/offloads/{offload['uuid']}"
    client.patch(url, json={"tags": {"Art": tag}}, headers=setup.assistant)
    assert commit(client, setup, offload["uuid"], card).status_code == 200
    targets = {target for _, target in types_and_targets(client, setup, offload).values()}
    assert targets == {"03_GFX/v1/Logo.png", "03_GFX/v2/logo.png"}


@pytest.mark.parametrize("keep", ["all", "together"])
def test_what_belongs_together_is_never_split(client: TestClient, setup: Setup, keep: str) -> None:
    """Keeping all keeps every folder; else only the ones a clip, card or package needs."""
    kept_together = {
        "Old/Cam": ["C001.RDC/C001_001.R3D", "C001.RDC/C001_002.R3D", "C001.RDC/C001.RMD"],
        "Old/Sony": ["PRIVATE/M4ROOT/CLIP/C0001.MP4", "PRIVATE/M4ROOT/MEDIAPRO.XML"],
        "Old": [f"VFX/shot.{n:04}.exr" for n in range(1, 4)],
        "Old/Edit": ["Show.fcpbundle/a.plist", "Show.fcpbundle/Media/b.mov"],
        "Old/Docs/2024": ["notes.pdf"],
    }
    parts = [(folder, part) for folder, found in kept_together.items() for part in found]
    card = [(f"{folder}/{part}", 1) for folder, part in parts]
    choice = {
        "tags": {"Old": {"asset_type": "graphics"}},
        "copy_rows": [copy_row("graphics", "graphics", keep=keep)],
    }
    offload = register(client, setup, card, **{**BY_HAND, **choice})["offload"]
    lines = plan_lines(client, setup, offload["uuid"])
    assert {path: line["target"] for path, line in lines.items()} == {
        f"{folder}/{part}": f"03_GFX/{part}" if keep == "together" else f"03_GFX/{folder}/{part}"
        for folder, part in parts
    }


CLIPS = [f"A001.RDM/C00{n}.RDC" for n in (1, 2)]
INDEX = "A001.RDM/digital_magazine.bdm"
RED_MAGAZINE = [
    *((f"{c}/x_001.R3D", 9) for c in CLIPS),
    (INDEX, 1),
    ("A001.RDM/.DS_Store", 1),
    ("b.wav", 1),
]


@pytest.mark.parametrize(
    ("choice", "target"),
    [
        ({}, f"01_ORIGINALS/03/A/A001/{INDEX}"),
        ({"exclude": CLIPS[:1]}, f"04_PROJECTS/{INDEX}"),
        (
            {"copy_rows": [{"match": {"path": f"{CLIPS[0]}/**"}, "in_place": True}]},
            f"04_PROJECTS/{INDEX}",
        ),
        ({"exclude": CLIPS}, None),
    ],
)
def test_index_files_follow_the_first_copied_clip(
    client: TestClient, setup: Setup, choice: dict, target: str | None
) -> None:
    tags = {CLIPS[1]: {"path_templates": ["projects"]}}
    offload = register(client, setup, RED_MAGAZINE, tags=tags, **choice)["offload"]
    plan = types_and_targets(client, setup, offload)
    assert plan[INDEX] == ("card_extras", target)
    assert plan["A001.RDM/.DS_Store"][1] is None


def test_the_automatic_tags_can_be_edited(client: TestClient, setup: Setup) -> None:
    url = "/api/v1/settings/automatic-tags"
    card = [("a.braw", 1), ("b.mov", 1)]

    def save(rows: list[dict]) -> int:
        return client.put(url, json={"rows": rows}, headers=setup.producer).status_code

    assert waiting(preview(client, setup, card)) == {None: ["b.mov"], "ocf": ["a.braw"]}
    seeded = client.get(url, headers=setup.producer).json()["rows"]
    mov = {"match": {"path": "**/*.mov"}, "asset_type": "ocf"}
    assert save([mov, *seeded]) == 200
    assert waiting(preview(client, setup, card)) == {"ocf": ["a.braw", "b.mov"]}
    assert save([mov]) == 200
    assert waiting(preview(client, setup, card)) == {None: ["a.braw"], "ocf": ["b.mov"]}

    types = client.get("/api/v1/asset-types", headers=setup.producer).json()
    graphics = next(t["uuid"] for t in types if t["key"] == "graphics")
    client.post(f"/api/v1/asset-types/{graphics}/archive", headers=setup.producer)
    assert save([{**mov, "asset_type": "graphics"}]) == 409
    assert save([{**mov, "asset_type": "nope"}]) == 404


def test_a_missing_value_names_the_folder_it_is_for(client: TestClient, setup: Setup) -> None:
    tags = {"Audio": {"asset_type": "audio", "path_templates": ["audio"]}}
    result = preview(client, setup, [("Audio/a.wav", 1)], tags=tags)
    [missing] = result["missing_variables"]
    assert (missing["name"], missing["paths"]) == ("session", ["Audio"])


@pytest.mark.parametrize(
    ("tags", "status", "code"),
    [
        ({"NOPE": {"asset_type": "audio"}}, 422, "unknown_tag_path"),
        ({"SOUND": {"asset_type": "nope"}}, 404, "unknown_asset_type"),
        ({"SOUND": {"path_templates": ["nope"]}}, 404, "unknown_path_template"),
        ({"SOUND": {"path_templates": ["project_root"]}}, 422, "path_not_offloadable"),
        ({"SOUND": {"path_templates": ["proxy"]}}, 422, "path_not_offloadable"),  # a render path
        (
            {"SOUND": {"asset_type": "audio", "path_templates": ["shared", "ocf"]}},
            422,
            "same_location_twice",
        ),
        ({"SOUND": {}}, 422, "validation_failed"),
    ],
)
def test_wrong_tags_are_refused(
    client: TestClient, setup: Setup, tags: dict, status: int, code: str
) -> None:
    add_path_template(client, setup, "shared", "Shared/Audio")
    refused = preview(client, setup, RED_CARD, status, tags=tags)
    assert refused["error"]["code"] == code


def test_tags_can_change_until_the_commit(
    client: TestClient, setup: Setup, admin_headers: H
) -> None:
    jobs = [job_body(setup.workflow), job_body(None)]
    offload = start_and_upload(client, setup, RED_CARD, jobs=jobs)
    url = f"/api/v1/offloads/{offload['uuid']}"
    tags = {"SOUND": {"asset_type": "audio", "path_templates": ["audio"]}}
    patched = client.patch(url, json={"tags": tags}, headers=setup.assistant)
    assert patched.status_code == 200, patched.text
    assert patched.json()["tags"]["SOUND"]["asset_type"] == "audio"
    assert commit(client, setup, offload["uuid"], RED_CARD).status_code == 200
    assert types_and_targets(client, setup, offload)["SOUND/T001.WAV"][0] == "audio"
    log = client.get(f"/api/v1/admin/audit?entity_uuid={offload['uuid']}", headers=admin_headers)
    update = next(e for e in log.json()["items"] if e["action"] == "offload.update")
    assert update["after_json"]["tags"] == tags


def test_a_tag_the_automatic_list_gives_cannot_be_archived(
    client: TestClient, setup: Setup
) -> None:
    rows = [{"match": {"path": "**/*.mov"}, "asset_type": "graphics"}]
    client.put("/api/v1/settings/automatic-tags", json={"rows": rows}, headers=setup.producer)
    types = client.get("/api/v1/asset-types", headers=setup.producer).json()
    uuid = next(t["uuid"] for t in types if t["key"] == "graphics")
    refused = client.post(f"/api/v1/asset-types/{uuid}/archive", headers=setup.producer)
    assert refused.json()["error"]["code"] == "asset_type_in_use"


def test_a_rows_folder_counts_for_sequences_and_packages_are_no_footage(
    client: TestClient, setup: Setup
) -> None:
    frames = [(f"Old/VFX/shot.{n:04}.exr", 1) for n in range(1, 4)]
    package = [("Show.dra/a.braw", 1), ("Show.dra/project.drp", 1)]
    tags = {"Old": {"asset_type": "graphics"}, "Show.dra": {"path_templates": ["projects"]}}
    rows = [{"match": {"path": "**/VFX/**"}, "path_templates": ["graphics"]}]
    result = preview(client, setup, [*frames, *package], tags=tags, copy_rows=rows)
    assert result["untagged"] == ["Show.dra"]
    tags["Show.dra"]["asset_type"] = "projects"
    by_hand = {**BY_HAND, "tags": tags, "copy_rows": rows}
    offload = register(client, setup, [*frames, *package], **by_hand)["offload"]
    plan = types_and_targets(client, setup, offload)
    assert plan["Old/VFX/shot.0001.exr"][1] == "03_GFX/VFX/shot.0001.exr"


def test_a_file_cannot_take_the_name_of_a_folder(client: TestClient, setup: Setup) -> None:
    tag = {"asset_type": "graphics", "path_templates": ["graphics"]}
    card = [("A/Logo", 1), ("B/Logo/x.png", 1)]
    result = preview(client, setup, card, tags={"A": tag, "B": tag})
    assert result["conflicts"] == ["NAS/Projects/WAH-7/03_GFX/Logo"]
