"""`wah-server clips regroup`: re-running grouping over a roll registered with older rules."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.offload_helpers import Setup, make_setup, register
from wah_server.cli import main
from wah_server.db.engine import transaction
from wah_server.models import Asset, AssetFile, AuditLog, CardFormat, Offload
from wah_server.services import clip_grouping

H = dict[str, str]
ARRI = "C004R25P/C004C008_250110_R25P"
CARD = [
    *[(f"{ARRI}/C004C008_250110_R25P.{n}.arx", 100) for n in range(1360857, 1360860)],
    (f"{ARRI}/C004C008_250110_R25P.xml", 5),
    *[(f"VFX/shot.{n:04}.exr", 10) for n in range(1, 4)],
    *[(f"VFX/plate_{n:04}.dpx", 10) for n in range(1, 5)],
    ("SOUND/T001.WAV", 50),
]
SHOT_RECORD = {
    "path": "VFX/shot.0001.exr",
    "format": "exr",
    "status": "extracted",
    "source": "wah_probe",
    "sequence": {"frames": 3, "firstFrame": 1, "lastFrame": 3},
    "fields": {"codec": "exr", "width": 4096},
}


@pytest.fixture
def setup(client: TestClient, admin_headers: H) -> Setup:
    return make_setup(client, admin_headers)


def _register_with_old_rules(client: TestClient, setup: Setup, mp: pytest.MonkeyPatch) -> str:
    """Rule version 1: no ARRI rule, no sequences — every frame its own clip."""
    with mp.context() as patch:
        patch.setattr(clip_grouping.sequences, "stills_sequences", lambda _p, types: ([], set()))
        patch.setitem(clip_grouping.RULES, CardFormat.ARRI, lambda _p: ([], set()))
        # Without the ARRI rule its .xml is a loose document, so it needs a tag.
        tagged = ("VFX", f"{ARRI}/C004C008_250110_R25P.xml")
        register(client, setup, CARD, tags={path: {"asset_type": "ocf"} for path in tagged})
    with transaction(write=True) as db:
        roll = db.scalars(select(Offload)).one()
        roll.card_format = CardFormat.GENERIC
        clips = {c.name: c for c in db.scalars(select(Asset))}
        clips["shot.0001"].metadata_json = SHOT_RECORD
        return roll.uuid


def _edit(client: TestClient, setup: Setup, clip_name: str) -> None:
    with transaction(write=False) as db:
        uuid = db.scalar(select(Asset.uuid).where(Asset.name == clip_name))
    url = f"/api/v1/clips/{uuid}"
    assert client.patch(url, json={"reel_name": "X"}, headers=setup.producer).status_code == 200


def _members() -> dict[str, list[str]]:
    with transaction(write=False) as db:
        rows = db.execute(
            select(Asset.name, AssetFile.card_relative_path)
            .join(AssetFile, AssetFile.asset_id == Asset.id)
            .where(AssetFile.source_file_id.is_(None))
        ).all()
    members: dict[str, list[str]] = {}
    for name, path in rows:
        members.setdefault(name, []).append(str(path))
    return {name: sorted(paths) for name, paths in members.items()}


def test_regroup_makes_arri_and_sequence_clips_and_keeps_edited_ones(
    client: TestClient,
    setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    roll_uuid = _register_with_old_rules(client, setup, monkeypatch)
    assert "plate_0001" in _members()
    _edit(client, setup, "plate_0002")

    assert main(["clips", "regroup", "--roll", roll_uuid]) == 0
    out = capsys.readouterr().out
    assert "A001 (arri): 12 -> 5 clips; 3 created, 10 removed, 1 metadata" in out
    assert "kept (edited or in use, would have vanished): plate_0002" in out
    members = _members()
    assert sorted(members) == ["C004C008_250110_R25P", "T001", "plate", "plate_0002", "shot"]
    assert members["C004C008_250110_R25P"][-1] == f"{ARRI}/C004C008_250110_R25P.xml"
    assert members["plate"] == [f"VFX/plate_{n:04}.dpx" for n in (1, 3, 4)]
    with transaction(write=False) as db:
        roll = db.scalars(select(Offload)).one()
        shot = db.scalars(select(Asset).where(Asset.name == "shot")).one()
        audit = db.scalars(select(AuditLog).where(AuditLog.action == "roll.regroup")).one()
        assert roll.card_format is CardFormat.ARRI
        assert (shot.grouping_rule, shot.rule_version, shot.width) == ("sequence", 4, 4096)
        assert (shot.first_frame, shot.last_frame, shot.frame_count) == (1, 3, 3)
        assert shot.metadata_json == SHOT_RECORD
        assert audit.after_json is not None and audit.after_json["created"] == 3


def test_regroup_is_idempotent(
    client: TestClient,
    setup: Setup,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    roll_uuid = _register_with_old_rules(client, setup, monkeypatch)
    with transaction(write=False) as db:
        project_uuid = db.scalars(select(Offload)).one().project_uuid
    assert main(["clips", "regroup", "--project", project_uuid]) == 0
    before = _members()
    capsys.readouterr()
    assert main(["clips", "regroup", "--roll", roll_uuid]) == 0
    assert "4 -> 4 clips; 0 created, 0 removed" in capsys.readouterr().out
    assert _members() == before
