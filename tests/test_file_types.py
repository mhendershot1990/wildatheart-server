"""The File types page: editable extension and name lists used by clip grouping."""

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import login, make_user
from tests.ui_helpers import csrf_from, ui_login
from wah_server.db.engine import transaction
from wah_server.models import FileRole, Role
from wah_server.services.clip_grouping import DEFAULT_TYPES, group_files
from wah_server.services.file_types import load_file_types

PAGE = "/admin/file-types"


def _admin(client: TestClient) -> str:
    make_user("root", Role.ADMIN)
    assert ui_login(client, "root").status_code == 303
    page = client.get(PAGE)
    assert page.status_code == 200
    assert "Frame sequences" in page.text
    return csrf_from(page.text)


def _save(client: TestClient, csrf: str, kind: str, entries: str) -> str:
    with transaction(write=False) as db:
        version = db.execute(
            text("SELECT version FROM config WHERE kind = 'file_types' AND key = :k"),
            {"k": kind},
        ).scalar_one()
    body = {"csrf_token": csrf, "version": str(version), "entries": entries}
    return client.post(f"{PAGE}/{kind}", data=body).text


def test_seeded_lists_match_the_old_constants(client: TestClient) -> None:
    with transaction(write=False) as db:
        assert load_file_types(db) == DEFAULT_TYPES


def test_a_new_extension_becomes_clips(client: TestClient) -> None:
    csrf = _admin(client)
    assert "Saved Video" in _save(client, csrf, "video", "MOV, mp4\n.Xyz")
    with transaction(write=False) as db:
        types = load_file_types(db)
    assert types.video == {"mov", "mp4", "xyz"}
    grouping = group_files(["CARD/take.xyz", "CARD/old.mxf"], types)
    assert [c.name for c in grouping.clips] == ["take"]
    assert grouping.loose == {"CARD/old.mxf": FileRole.OTHER}, "mxf was taken off the list"


def test_ignored_names_and_bad_entries(client: TestClient) -> None:
    csrf = _admin(client)
    _save(client, csrf, "ignored_folder", ".trashes, CACHE")
    with transaction(write=False) as db:
        types = load_file_types(db)
    assert group_files(["Cache/a.mov"], types).loose == {"Cache/a.mov": FileRole.SYSTEM}
    refused = _save(client, csrf, "audio", "wav, not/ok")
    assert "isn" in refused and "not/ok" in refused


def test_api_returns_the_lists_and_reflects_edits(client: TestClient) -> None:
    make_user("viewer", Role.VIEWER)
    headers = login(client, "viewer")
    defaults = client.get("/api/v1/file-types", headers=headers)
    assert defaults.status_code == 200
    assert defaults.json()["frame"] == sorted(DEFAULT_TYPES.frame)
    assert set(defaults.json()) == {
        "video",
        "audio",
        "still",
        "frame",
        "ignored_file",
        "ignored_folder",
    }
    _save(client, _admin(client), "frame", "DPX, .exr jpg")
    edited = client.get("/api/v1/file-types", headers=headers).json()
    assert edited["frame"] == ["dpx", "exr", "jpg"]
    assert client.get("/api/v1/file-types").status_code == 401
