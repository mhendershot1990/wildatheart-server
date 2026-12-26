"""The example storage playbook imports into a fresh database and resolves real paths."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.offload_helpers import Setup, make_setup, register
from wah_server.auth.principal import Actor
from wah_server.services.pipeline_config.importer import run_import
from wah_server.services.pipeline_config.yaml_io import parse_yaml

H = dict[str, str]
PLAYBOOK = Path(__file__).parents[1] / "examples" / "pipeline" / "wah-playbook-v1.yaml"
FIELDS = {"program": "CAP", "publish_date": "2026-03-01", "short_title": "Grace-Notes"}
EPISODE_ROOT = "02_PODCASTS/CAP/2026/2026-03-01_CAP_Grace-Notes"
CARD = [("SOUND/T001.WAV", 500), ("A001_C001.braw", 1000)]


def _import() -> list[str]:
    config = parse_yaml(PLAYBOOK.read_text(encoding="utf-8"))
    return run_import(Actor.system("test"), config, dry_run=False, archive=False)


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
    url = f"/api/v1/projects/{project['uuid']}/paths/resolve"
    body = {"path_template": path_template, "variables": variables}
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

    final = _resolve(client, setup, episode, "final", ext="mov")
    assert final["relative_path"] == "03_DELIVERABLES/FINAL/CAP_Grace-Notes_v01.mov"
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


def test_a_podcast_day_is_split_by_its_template(client: TestClient, setup: Setup) -> None:
    listed = client.get("/api/v1/offload-templates", headers=setup.assistant).json()
    template = next(t["uuid"] for t in listed if t["key"] == "podcast_day")
    committed = register(client, setup, CARD, template=template)
    url = f"/api/v1/offloads/{committed['offload']['uuid']}/plan"
    lines = client.get(url, headers=setup.assistant).json()["lines"]
    targets = {line["path"]: (line["asset_type"], line["target_folder"]) for line in lines}
    assert targets["SOUND/T001.WAV"] == ("audio_original", "01_ORIGINALS/AUDIO/03/A001")
    assert targets["A001_C001.braw"] == ("ocf", "01_ORIGINALS/VIDEO/03/A001")
