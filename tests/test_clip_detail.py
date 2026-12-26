"""GET /clips/{uuid}: the clip's files and proxies, with paths on the calling workstation."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.resolve_helpers import ClipSpec, Studio, add_clip, add_roll, make_studio
from wah_server.db.engine import transaction
from wah_server.db.types import utcnow
from wah_server.models import AssetFile, CopyJob, Offload, OffloadDestination, VerifyMode

H = dict[str, str]
JOBS = "/api/v1/resolve-jobs"
WORKER = {"worker_kind": "headless", "resolve_version": "20.2", "cloud_ready": False}


@pytest.fixture
def studio(client: TestClient, admin_headers: H) -> Studio:
    made = make_studio(client, admin_headers)
    add_roll(made, "A001", 1, "A")
    return made


def render_proxy(studio: Studio, clip: str) -> None:
    """The plugin, as a worker, renders and links the clip's proxy."""
    client, editor = studio.client, studio.editor
    sent = studio.send(clips=[clip], workflow="proxies")
    assert sent["status"] == 201, sent
    job = sent["jobs"][0]["uuid"]
    claimed = client.post(f"{JOBS}/claim", json=WORKER, headers=editor)
    item = claimed.json()["items"][0]["uuid"]
    body = {"step": 2, "item": item, "ext": "mov"}
    out = client.post(f"{JOBS}/{job}/outputs", json=body, headers=editor).json()
    done = {"asset": out["asset_uuid"], "step": 2, "size_bytes": 7, "linked_in_resolve": True}
    report = {"status": "completed", "outputs": [done]}
    patched = client.patch(f"{JOBS}/{job}/items/{item}", json=report, headers=editor)
    assert patched.status_code == 200, patched.text


def verify_copy(label: str) -> None:
    with transaction(write=True) as db:
        media = db.scalars(select(AssetFile).where(AssetFile.card_relative_path.is_not(None))).one()
        media.checksum_algo, media.checksum = "xxh64", "abc"
        destination = OffloadDestination(
            label=label, destination_path="x", absolute_destination_path="/x"
        )
        offload = db.scalars(select(Offload)).one()
        verified = VerifyMode.VERIFIED
        db.add(
            CopyJob(offload=offload, attempt=1, verify_mode=verified, destinations=[destination])
        )
        db.flush()
        db.add(
            AssetFile(
                asset_id=media.asset_id,
                project_id=media.project_id,
                offload_id=media.offload_id,
                asset_type_id=media.asset_type_id,
                role=media.role,
                filename=media.filename,
                extension=media.extension,
                source_file_id=media.id,
                offload_destination_id=destination.id,
                path="x",
                checksum="abc",
                verified_at=utcnow(),
            )
        )


def test_files_and_proxies_resolve_on_the_calling_workstation(studio: Studio) -> None:
    clip = add_clip(ClipSpec("A001", "A001C001"))
    render_proxy(studio, clip)
    verify_copy("NAS")
    root = studio.project["root_path"]

    detail = studio.client.get(f"/api/v1/clips/{clip}", headers=studio.editor).json()

    assert detail["camera_uuid"] is not None
    assert detail["shoot_day_uuid"] == studio.days[1]
    [media] = detail["files"]
    assert media["role"] == "essence"
    assert media["relative_path"] == "01_ORIGINALS/A001/A001C001.mov"
    assert media["absolute_path"] == f"/Volumes/WAH/{root}/01_ORIGINALS/A001/A001C001.mov"
    assert media["verified_copies"] == 1
    [proxy] = detail["proxies"]
    assert proxy["render_preset_key"] == "proxy_nas"
    assert proxy["status"] == "written"
    assert proxy["relative_path"] == "Proxies/proxy_nas/D01/A001/A001C001.mov"
    assert proxy["absolute_path"] == f"/Volumes/WAH/{proxy['root_relative_path']}"
    assert proxy["linked_in_resolve_at"] is not None


def test_paths_are_null_without_a_mounting_workstation(studio: Studio) -> None:
    clip = add_clip(ClipSpec("A001", "A001C001"))
    render_proxy(studio, clip)
    headers = {"Authorization": studio.editor["Authorization"]}

    detail = studio.client.get(f"/api/v1/clips/{clip}", headers=headers).json()

    assert detail["files"][0]["absolute_path"] is None
    assert detail["files"][0]["verified_copies"] == 0
    assert detail["proxies"][0]["absolute_path"] is None
    assert detail["proxies"][0]["root_relative_path"].endswith("A001C001.mov")


def test_a_clip_without_proxies(studio: Studio) -> None:
    clip = add_clip(ClipSpec("A001", "A001C002"))
    detail = studio.client.get(f"/api/v1/clips/{clip}", headers=studio.producer).json()
    assert detail["proxies"] == []
    assert len(detail["files"]) == 1
