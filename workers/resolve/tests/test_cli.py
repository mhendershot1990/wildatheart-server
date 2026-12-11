from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.helpers import base_job
from wah_resolve import cli, session
from wah_resolve.plan import plan_job
from wah_resolve.session import ResolveSession, ResolveUnavailableError
from wah_resolve.spec import parse_job

EXAMPLE = Path(__file__).parent.parent / "job.example.json"


def test_dry_run_prints_plan_without_resolve(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_resolve() -> ResolveSession:
        raise AssertionError("dry run must not connect")

    monkeypatch.setattr(ResolveSession, "connect", staticmethod(no_resolve))
    assert cli.main([str(EXAMPLE), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "bin 01_ORIGINALS/VIDEO/03/A/A001" in out
    assert "IMG_0001: no_timecode" in out
    assert "start 10:00:00:00 at assumed 25" in out
    assert "A001C001 -> /Volumes/LucidLink/CAP/PROXIES/03/A001C001.mov + LinkProxyMedia" in out


def test_plan_lists_layout_and_audio_matches() -> None:
    job = base_job(audio_sources="all")
    job["clips"][1]["timecode"] = "11:00:00:00"
    job["recipe"]["steps"].append(
        {"type": "render", "options": {"preset": "r", "output": "timeline"}}
    )
    job["render_presets"] = {"r": {"resolve_preset_name": "Review"}}
    job["outputs"] = {"r": {"timeline": "/out/day.mov"}}
    lines = plan_job(parse_job(job))
    assert "    A001C002: no_audio_match" in lines
    assert "    REC01: audio 1 (MixPre) record 899750" in lines
    assert "    day timeline -> /out/day.mov" in lines


def test_plan_cloud_and_missing_outputs() -> None:
    job = base_job([{"type": "open_project"}, {"type": "render", "options": {"preset": "x"}}])
    job["resolve_project"] = {"kind": "cloud", "project_name": "C", "cloud_media_path": "/m"}
    job["render_presets"] = {"x": {"resolve_preset_name": "X"}}
    lines = plan_job(parse_job(job))
    assert "    cloud project 'C' media /m sync none" in lines
    assert "    preset 'x' or its outputs missing" in lines


def test_plan_without_timecode_has_no_timeline() -> None:
    job = base_job([{"type": "build_timeline"}], audio_clips=[], audio_sources="all")
    for clip in job["clips"]:
        clip["timecode"] = None
    assert "    nothing with timecode: no timeline" in plan_job(parse_job(job))


def test_bad_job_file_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "job.json"
    bad.write_text("{not json")
    assert cli.main([str(bad)]) == 2
    assert "can't read" in capsys.readouterr().err


def test_run_without_resolve_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable() -> ResolveSession:
        raise ResolveUnavailableError("Resolve isn't running")

    monkeypatch.setattr(ResolveSession, "connect", staticmethod(unavailable))
    assert cli.main([str(EXAMPLE)]) == 2
    assert "Resolve isn't running" in capsys.readouterr().err


def test_run_prints_result_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.fake import build_fake
    from tests.helpers import base_state

    job_file = tmp_path / "job.json"
    job_file.write_text(json.dumps(base_job()))
    fake = build_fake(base_state())
    monkeypatch.setattr(ResolveSession, "connect", staticmethod(lambda: ResolveSession(fake)))
    assert cli.main([str(job_file)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "completed"


def test_module_path_from_env_and_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RESOLVE_SCRIPT_API", "/x/Scripting")
    assert session.module_path() == Path("/x/Scripting/Modules/DaVinciResolveScript.py")
    monkeypatch.delenv("RESOLVE_SCRIPT_API")
    monkeypatch.setattr(sys, "platform", "darwin")
    assert "Blackmagic Design" in str(session.module_path())


def test_missing_module_is_reported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("RESOLVE_SCRIPT_API", str(tmp_path))
    monkeypatch.delitem(sys.modules, "DaVinciResolveScript", raising=False)
    with pytest.raises(ResolveUnavailableError, match="not found"):
        session.load_script_module()


def test_connect_reports_resolve_not_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    modules = tmp_path / "Modules"
    modules.mkdir()
    (modules / "DaVinciResolveScript.py").write_text("def scriptapp(name):\n    return None\n")
    monkeypatch.setenv("RESOLVE_SCRIPT_API", str(tmp_path))
    monkeypatch.delitem(sys.modules, "DaVinciResolveScript", raising=False)
    with pytest.raises(ResolveUnavailableError, match="External scripting"):
        ResolveSession.connect()
    monkeypatch.delitem(sys.modules, "DaVinciResolveScript", raising=False)


def test_session_const_and_project() -> None:
    from tests.fake import FakeResolve

    s = ResolveSession(FakeResolve())
    assert s.const("CLOUD_SYNC_NONE") == "CLOUD_SYNC_NONE"
    with pytest.raises(ResolveUnavailableError):
        s.const("NOPE")
    with pytest.raises(ResolveUnavailableError):
        s.project()
