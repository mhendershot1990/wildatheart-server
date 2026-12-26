"""Clip metadata uploads, manual corrections and listing endpoints (dev-docs/03 §7)."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import login, make_user
from tests.copyd_sim import Copyd
from tests.offload_helpers import Setup, make_setup, register
from wah_server.models import Role

H = dict[str, str]
R3D = "A001_C001_0101XX.RDC/A001_C001_0101XX_001.R3D"


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    return make_setup(client, admin_headers)


@pytest.fixture
def copyd(client: TestClient, setup: Setup) -> Copyd:
    copyd = Copyd(client, setup, register(client, setup)["offload"])
    copyd.accept_and_run()
    copyd.event("job.completed", state="completed", destinations=copyd.destinations("completed"))
    copyd.upload_log(copyd.log_lines())
    return copyd


def _metadata(
    copyd: Copyd, records: list[dict], page: int = 1, final: bool = True, **header: str
) -> dict:
    header = {"jobId": "JOB-1", "probedAt": "2026-12-10T10:00:00Z", **header}
    lines = [{"schema": "wah-metadata/1", **header}, *records]
    if final:
        lines.append({"summary": {"extracted": len(records)}})
    url = f"/api/v1/copy-jobs/{copyd.copy_job['uuid']}/clip-metadata"
    return copyd.client.post(url, json={"page": page, "lines": lines}, headers=copyd.headers).json()


def _clips(copyd: Copyd) -> dict[str, dict]:
    url = f"/api/v1/projects/{copyd.setup.project['uuid']}/clips"
    items = copyd.client.get(url, headers=copyd.setup.producer).json()["items"]
    return {clip["clip_name"]: clip for clip in items}


RED_RECORD = {
    "path": R3D,
    "clip": "A001_C001_0101XX",
    "format": "r3d",
    "status": "partial",
    "source": "header",
    "segments": 2,
    "fields": {"reelName": "A001", "fps": "24000/1001", "cameraModel": "V-RAPTOR"},
}
WAV_RECORD = {
    "path": "SOUND/T001.WAV",
    "format": "wav",
    "status": "extracted",
    "source": "wah_probe",
    "fields": {"audioCodec": "pcm_s24le", "audioChannels": 2, "durationFrames": 600},
}


def test_metadata_fills_clips_and_flags_the_rest(copyd: Copyd) -> None:
    unknown = {"path": "NOT/ON/CARD.MOV", "status": "extracted", "fields": {}}
    result = _metadata(copyd, [RED_RECORD, WAV_RECORD, unknown])
    assert result == {"result": "completed", "matched": 2, "unmatched": ["NOT/ON/CARD.MOV"]}
    clips = _clips(copyd)
    red = clips["A001_C001_0101XX"]
    assert (red["metadata_status"], red["metadata_source"]) == ("extracted", "header")
    assert (red["reel_name"], red["fps"], red["camera_model"]) == ("A001", "24000/1001", "V-RAPTOR")
    assert clips["T001"]["audio_channels"] == 2
    assert clips["T001"]["metadata_source"] == "wah_probe"
    assert clips["IMG_0001"]["metadata_status"] == "failed", "no record: failed"

    url = f"/api/v1/issues?offload={copyd.offload['uuid']}&open=true"
    issues = copyd.client.get(url, headers=copyd.headers).json()["items"]
    assert [(i["kind"], i["severity"]) for i in issues] == [("metadata_failed", "warning")]
    assert copyd.roll()["status"] == "secured", "metadata never blocks secured"


def test_manual_corrections_survive_a_later_upload(client: TestClient, copyd: Copyd) -> None:
    _metadata(copyd, [RED_RECORD], final=False)
    red = _clips(copyd)["A001_C001_0101XX"]
    url = f"/api/v1/clips/{red['uuid']}"
    make_user("eve", Role.EDITOR)
    editor = {**login(client, "eve"), "If-Match": str(red["version"])}
    assert client.patch(url, json={"fps": "25"}, headers=copyd.headers).status_code == 403
    edited = client.patch(url, json={"fps": "25", "reel_name": "A001-X"}, headers=editor).json()
    assert (edited["fps"], edited["metadata_source"]) == ("25", "manual")

    again = {**RED_RECORD, "fields": {"fps": "24000/1001", "reelName": "A001"}}
    _metadata(copyd, [again], page=2)
    detail = client.get(url, headers=copyd.setup.producer).json()
    assert (detail["fps"], detail["reel_name"]) == ("25", "A001-X")
    assert detail["metadata_json"]["path"] == R3D, "the raw record is still kept"


def test_index_job_metadata_is_its_own_stream(client: TestClient, copyd: Copyd) -> None:
    """The in-place index job probes too: its file is not a resend of the copy job's."""
    _metadata(copyd, [WAV_RECORD])
    red = _clips(copyd)["A001_C001_0101XX"]
    make_user("eve", Role.EDITOR)
    editor = {**login(client, "eve"), "If-Match": str(red["version"])}
    client.patch(f"/api/v1/clips/{red['uuid']}", json={"fps": "25"}, headers=editor)
    result = _metadata(
        copyd, [RED_RECORD, {**WAV_RECORD, "fields": {"audioChannels": 6}}], jobId="IDX-1"
    )
    assert (result["result"], result["matched"]) == ("completed", 2)
    clips = _clips(copyd)
    assert clips["T001"]["audio_channels"] == 6
    assert clips["A001_C001_0101XX"]["fps"] == "25", "the manual correction still wins"
    assert clips["A001_C001_0101XX"]["metadata_source"] == "manual"


def test_probe_after_a_retry_is_its_own_stream(copyd: Copyd) -> None:
    """wah-copyd reprobes the same job after a retry; only probedAt tells the files apart."""
    assert _metadata(copyd, [WAV_RECORD], final=False)["result"] == "stored"
    again = {**WAV_RECORD, "fields": {"audioChannels": 4}}
    later = "2026-12-10T11:00:00Z"
    assert _metadata(copyd, [again], final=False, probedAt=later)["result"] == "stored"
    assert _clips(copyd)["T001"]["audio_channels"] == 4
    # Page 2 carries no header: it continues the newest stream, not the first probe's.
    url = f"/api/v1/copy-jobs/{copyd.copy_job['uuid']}/clip-metadata"
    body = {"page": 2, "lines": [{"summary": {"extracted": 1}}]}
    assert copyd.client.post(url, json=body, headers=copyd.headers).json()["result"] == "completed"
    resent = copyd.client.post(url, json=body, headers=copyd.headers).json()
    assert resent["result"] == "duplicate"


def test_metadata_pages_are_idempotent(copyd: Copyd) -> None:
    assert _metadata(copyd, [WAV_RECORD], final=False)["result"] == "stored"
    assert _metadata(copyd, [WAV_RECORD], final=False)["result"] == "duplicate"
    bad = copyd.client.post(
        f"/api/v1/copy-jobs/{copyd.copy_job['uuid']}/clip-metadata",
        json={"page": 9, "lines": [{"schema": "something-else/1"}]},
        headers=copyd.headers,
    )
    assert bad.json()["error"]["code"] == "unknown_metadata"


def test_listing_offloads_and_files(copyd: Copyd) -> None:
    client, headers = copyd.client, copyd.setup.producer
    project = copyd.setup.project["uuid"]
    offloads = client.get(f"/api/v1/offloads?project={project}", headers=headers).json()["items"]
    assert [o["status"] for o in offloads] == ["completed"]
    url = f"/api/v1/offloads/{copyd.offload['uuid']}/files"
    first = client.get(f"{url}?limit=4", headers=headers).json()
    rest = client.get(f"{url}?limit=4&cursor={first['next_cursor']}", headers=headers).json()
    assert len(first["items"]) == 4 and len(rest["items"]) == 2
    assert rest["next_cursor"] is None
    statuses = {f["card_relative_path"]: f["copy_status"] for f in first["items"] + rest["items"]}
    assert statuses.pop(".DS_Store") == "not_planned"
    assert set(statuses.values()) == {"secured"}
    missing = client.get(f"{url}?copy_status=missing", headers=headers).json()
    assert missing["items"] == []
