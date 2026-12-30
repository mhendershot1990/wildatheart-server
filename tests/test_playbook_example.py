"""The example storage playbook imports into a fresh database and resolves real paths."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.offload_helpers import Setup, job_body, make_setup, plan_lines, register
from wah_server.auth.principal import Actor
from wah_server.db.engine import transaction
from wah_server.schemas.pipeline import PipelineConfig
from wah_server.services.pipeline_config.export import export_dict
from wah_server.services.pipeline_config.importer import run_import
from wah_server.services.pipeline_config.yaml_io import parse_yaml

H = dict[str, str]
PLAYBOOK = Path(__file__).parents[1] / "examples" / "pipeline" / "wah-playbook-v1.yaml"
FIELDS = {"program": "CAP", "publish_date": "2026-03-01", "short_title": "Grace-Notes"}
EPISODE_ROOT = "02_PODCASTS/CAP/2026/2026-03-01_CAP_Grace-Notes"


def _import() -> list[str]:
    config = parse_yaml(PLAYBOOK.read_text(encoding="utf-8"))
    return run_import(Actor.system("test"), config, dry_run=False, archive=False)


def test_it_changes_nothing_in_the_automatic_tags_and_round_trips() -> None:
    assert not [line for line in _import() if "automatic_tags" in line], "same as the seeded list"
    with transaction(write=False) as db:
        exported = PipelineConfig.model_validate(export_dict(db))
    assert run_import(Actor.system("test"), exported, dry_run=True, archive=False) == []


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    """An existing project and workstation first, then the playbook on top."""
    made = make_setup(client, admin_headers)
    assert _import(), "a fresh database takes the whole file"
    assert _import() == [], "importing again changes nothing"
    return made


def _new_episode(client: TestClient, setup: Setup) -> dict:
    body = {"code": "CAP-012", "name": "Grace notes", "fields": FIELDS}
    response = client.post("/api/v1/projects", json=body, headers=setup.producer)
    assert response.status_code == 201, response.text
    return response.json()


def _resolve(
    client: TestClient, setup: Setup, project: dict, path_template: str, **variables: object
):
    """Each render's tag has the same key as its path template."""
    url = f"/api/v1/projects/{project['uuid']}/paths/resolve"
    body = {"path_template": path_template, "asset_type": path_template, "variables": variables}
    # Producers may resolve paths; the assistant's header names the workstation.
    station = {"X-WAH-Workstation": setup.assistant["X-WAH-Workstation"]}
    response = client.post(url, json=body, headers={**setup.producer, **station})
    return response.json()


def test_existing_projects_keep_their_folder(client: TestClient, setup: Setup) -> None:
    url = f"/api/v1/projects/{setup.project['uuid']}"
    assert client.get(url, headers=setup.producer).json()["root_path"] == "Projects/WAH-7"


def test_episode_folder_and_versioned_outputs(
    client: TestClient, setup: Setup, admin_headers: H
) -> None:
    episode = _new_episode(client, setup)
    assert episode["root_path"] == EPISODE_ROOT
    assert episode["storage_root_key"] == "primary"

    final = _resolve(client, setup, episode, "final", timeline="Trailer", ext="mov")
    assert final["relative_path"] == "03_DELIVERABLES/FINAL/CAP_Grace-Notes_Trailer_v01.mov"
    assert final["absolute_path"] == f"/Volumes/WAH-RAID/{EPISODE_ROOT}/{final['relative_path']}"
    subs = _resolve(client, setup, episode, "subtitles", lang="es", ext="srt")
    assert subs["relative_path"] == (
        "03_DELIVERABLES/FINAL/SUBTITLES/es/CAP_Grace-Notes_es_v01.srt"
    )

    proxy = _resolve(client, setup, episode, "proxy", session="S01", roll="A001")
    assert proxy["error"]["code"] == "root_not_mounted", "LucidLink isn't mounted yet"
    station = setup.assistant["X-WAH-Workstation"]
    mount = f"/api/v1/admin/workstations/{station}/mounts/lucid"
    client.put(mount, json={"mount_path": "/Volumes/Lucid"}, headers=admin_headers)
    proxy = _resolve(client, setup, episode, "proxy", session="S01", roll="A001")
    assert proxy["storage_root"] == "lucid"
    assert proxy["absolute_path"] == f"/Volumes/Lucid/PROXIES/{EPISODE_ROOT}/S01/A001"


def test_episode_skeleton(client: TestClient, setup: Setup) -> None:
    episode = _new_episode(client, setup)
    url = f"/api/v1/projects/{episode['uuid']}/skeleton"
    folders = client.get(url, headers=setup.producer).json()
    paths = {(f["storage_root"], f["root_relative_path"]) for f in folders}
    expected = [
        "",
        "/01_ORIGINALS/VIDEO",
        "/01_ORIGINALS/AUDIO",
        "/02_OTHER ASSETS/AUDIO",
        "/02_OTHER ASSETS/DOCUMENTS",
        "/02_OTHER ASSETS/GRAPHICS",
        "/02_OTHER ASSETS/VIDEO",
        "/03_DELIVERABLES/ARCHIVED PROJECT FILE",
        "/03_DELIVERABLES/FINAL",
        "/03_DELIVERABLES/FINAL/SUBTITLES",
        "/03_DELIVERABLES/REVIEW",
    ]
    assert paths == {("primary", EPISODE_ROOT + s) for s in expected} | {
        ("lucid", f"PROXIES/{EPISODE_ROOT}")
    }


def _targets(client: TestClient, setup: Setup, key: str, files: list[tuple[str, int]]) -> dict:
    """Each file's tag and path when a card or drive is offloaded with one of the workflows."""
    listed = client.get("/api/v1/workflows", headers=setup.assistant).json()
    workflow = next(w for w in listed if w["key"] == key)
    offload = register(client, setup, files, jobs=[job_body(workflow)])["offload"]
    lines = plan_lines(client, setup, offload["uuid"])
    return {path: (line["asset_type"], line["target"]) for path, line in lines.items()}


def test_a_podcast_day_is_split_by_its_workflow(client: TestClient, setup: Setup) -> None:
    card = [("SOUND/T001.WAV", 500), ("A001_C001.braw", 1000), ("A001_C001.sidecar", 1)]
    assert _targets(client, setup, "podcast_day", card) == {
        "SOUND/T001.WAV": ("audio_original", "01_ORIGINALS/AUDIO/03/A001/SOUND/T001.WAV"),
        "A001_C001.braw": ("ocf", "01_ORIGINALS/VIDEO/03/A001/A001_C001.braw"),
        "A001_C001.sidecar": ("ocf_sidecar", "01_ORIGINALS/VIDEO/03/A001/A001_C001.sidecar"),
    }


def test_an_old_project_drive_is_sorted(client: TestClient, setup: Setup) -> None:
    drive = [
        ("Old/Footage/CamA/A001_C001.braw", 1000),
        ("Old/Graphics/Titles/open.psd", 5),
        ("Old/Documents/Legal/release.pdf", 5),
    ]
    targets = _targets(client, setup, "old_project_drive", drive)
    assert [targets[path] for path, _ in drive] == [
        ("ocf", "01_ORIGINALS/VIDEO/03/CamA/A001_C001.braw"),
        ("graphics", "02_OTHER ASSETS/GRAPHICS/Titles/open.psd"),
        ("documents", "02_OTHER ASSETS/DOCUMENTS/Legal/release.pdf"),
    ]
