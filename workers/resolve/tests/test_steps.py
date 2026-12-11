"""Step behaviour against the fake Resolve beyond the conformance cases: errors and edges."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.fake.timeline import FakeTimeline
from tests.helpers import base_job, base_state, run, step

OPEN: dict[str, Any] = {"type": "open_project"}
IMPORT: dict[str, Any] = {"type": "import"}
BUILD: dict[str, Any] = {"type": "build_timeline"}


def test_full_ingest_day_saves_the_project() -> None:
    result, fake = run(base_job())
    assert result.status == "completed"
    assert fake.rec.names()[-1] == "ProjectManager.SaveProject"


def test_missing_local_project_without_create_fails_the_job() -> None:
    result, fake = run(base_job(), base_state(projects=[]))
    assert result.status == "failed"
    assert "not found" in result.steps[0].error
    assert len(result.steps) == 1
    assert "ProjectManager.SaveProject" not in fake.rec.names()


def test_missing_project_folder_without_create_fails() -> None:
    state = base_state(projects=[{"folder": "Other", "name": "CAP_Edit"}])
    result, _ = run(base_job([OPEN]), state)
    assert "folder" in result.steps[0].error


def test_local_project_needs_db_name() -> None:
    job = base_job([OPEN])
    job["resolve_project"] = job["resolve_project"] | {"db_name": None}
    result, _ = run(job)
    assert "db_name" in result.steps[0].error


def test_unknown_database_fails() -> None:
    job = base_job([OPEN])
    job["resolve_project"] |= {"db_type": "PostgreSQL", "db_name": "studio", "db_ip": "10.0.0.5"}
    result, fake = run(job)
    assert result.status == "failed"
    db_calls = [a for n, a in fake.rec.calls if n == "ProjectManager.SetCurrentDatabase"]
    assert db_calls == [({"DbType": "PostgreSQL", "DbName": "studio", "IpAddress": "10.0.0.5"},)]


def test_missing_cloud_project_without_create_fails() -> None:
    job = base_job([OPEN])
    job["resolve_project"] = {"kind": "cloud", "project_name": "X", "cloud_media_path": "/m"}
    result, fake = run(job)
    assert result.status == "failed"
    assert "ProjectManager.CreateCloudProject" not in fake.rec.names()


def test_cloud_project_needs_a_media_path() -> None:
    job = base_job([OPEN])
    job["resolve_project"] = {"kind": "cloud", "project_name": "X"}
    result, _ = run(job)
    assert "cloud_media_path" in result.steps[0].error


def test_file_resolve_cannot_import_fails_that_item_only() -> None:
    bad = base_job()["clips"][1]["path"]
    result, _ = run(base_job([OPEN, IMPORT]), base_state(missing_files=[bad]))
    assert result.status == "completed_with_errors"
    rows = {i.id: i for i in step(result, "import").items}
    assert rows["A001C002"].status == "failed"
    assert bad in rows["A001C002"].detail
    assert rows["A001C001"].status == "ok"


def test_steps_without_open_project_use_the_open_project() -> None:
    result, _ = run(base_job([IMPORT]))
    assert result.steps[0].ok is False  # nothing is open yet
    assert "no Resolve project is open" in result.steps[0].error


def test_build_timeline_without_import_fails_items() -> None:
    result, fake = run(base_job([OPEN, BUILD]))
    rows = step(result, "build_timeline")
    assert {i.status for i in rows.items} == {"failed"}
    assert rows.info["timeline"] is None
    assert fake.pm.current is not None and fake.pm.current.timelines == []


def test_unknown_length_fails_the_item() -> None:
    job = base_job([OPEN, IMPORT, BUILD])
    job["clips"][0]["duration_frames"] = None
    state = base_state()
    del state["media_frames"][job["clips"][0]["path"]]
    result, _ = run(job, state)
    assert step(result, "build_timeline").item("A001C001").detail == "unknown length"


def test_length_comes_from_resolve_when_spec_has_none() -> None:
    job = base_job([OPEN, IMPORT, BUILD])
    for clip in job["clips"]:
        clip["duration_frames"] = None
    result, fake = run(job)
    assert result.status == "completed"
    assert fake.pm.current is not None
    items = fake.pm.current.timelines[0].tracks["video"][0].items
    assert [i.end for i in items] == [249, 499]


def test_existing_v02_makes_v03_and_custom_templates() -> None:
    state = base_state()
    state["projects"][0]["timelines"] = [{"name": "CAP-D03"}, {"name": "CAP-D03_v02"}]
    build = {"type": "build_timeline", "options": {"name_template": "{project_code}-{session}",
                                                    "bin_template": "Days/{date}"}}  # fmt: skip
    result, fake = run(base_job([OPEN, IMPORT, build]), state)
    assert step(result, "build_timeline").info["timeline"] == "CAP-D03_v03"
    assert fake.pm.current is not None
    assert fake.pm.current.timelines[-1].bin_path == "Days/2026-12-10"
    assert fake.rec.violations == []


def test_editing_an_existing_timeline_is_recorded_as_a_violation() -> None:
    _, fake = run(base_job([OPEN]))
    existing = FakeTimeline("old", "", "25", fake.rec)
    existing.preexisting = True
    existing.SetStartTimecode("00:00:00:00")
    assert fake.rec.violations == ["Timeline.SetStartTimecode on old"]


def test_no_timeline_when_nothing_has_timecode() -> None:
    job = base_job([OPEN, IMPORT, BUILD], audio_clips=[], audio_sources="all")
    for clip in job["clips"]:
        clip["timecode"] = None
    result, _ = run(job)
    assert step(result, "build_timeline").info["timeline"] is None
    assert step(result, "build_timeline").item("A001C001").flags == ["no_timecode"]


def test_sync_skipped_without_audio_flags_every_video() -> None:
    job = base_job([OPEN, IMPORT, {"type": "sync_audio"}], audio_clips=[], audio_sources="all")
    result, fake = run(job)
    sync = step(result, "sync_audio")
    assert sync.info["synced"] is False
    assert {i.id for i in sync.items if i.flags == ["no_audio_match"]} == {
        "A001C001", "A001C002", "B001C001"
    }  # fmt: skip
    assert "MediaPool.AutoSyncAudio" not in fake.rec.names()


def test_waveform_sync_passes_channel_and_retain_options() -> None:
    options = {"mode": "waveform", "channel": 3, "retain_embedded_audio": True}
    result, fake = run(base_job([OPEN, IMPORT, {"type": "sync_audio", "options": options}]))
    assert step(result, "sync_audio").info["synced"] is True
    assert fake.pm.current is not None
    settings = fake.pm.current.pool.sync_calls[0]["settings"]
    assert settings["AUDIO_SYNC_MODE"] == "AUDIO_SYNC_WAVEFORM"
    assert settings["AUDIO_SYNC_CHANNEL_NUMBER"] == 3
    assert settings["AUDIO_SYNC_RETAIN_EMBEDDED_AUDIO"] is True


def test_mix_channel_uses_the_mix_constant() -> None:
    sync = {"type": "sync_audio", "options": {"channel": "mix"}}
    _, fake = run(base_job([OPEN, IMPORT, sync]))
    assert fake.pm.current is not None
    assert fake.pm.current.pool.sync_calls[0]["settings"]["AUDIO_SYNC_CHANNEL_NUMBER"] == -2


def test_render_without_preset_file_fails_when_preset_is_missing(tmp_path: Path) -> None:
    job = render_job(tmp_path, preset_file=None)
    result, fake = run(job)
    assert result.status == "failed"
    assert "not found in Resolve" in result.steps[-1].error
    assert "Resolve.ImportRenderPreset" not in fake.rec.names()


def test_preset_file_without_matching_name_fails(tmp_path: Path) -> None:
    state = base_state(preset_files={"/p.xml": "Some Other Name"})
    result, _ = run(render_job(tmp_path, preset_file="/p.xml"), state)
    assert "no preset is named" in result.steps[-1].error


def test_force_import_imports_even_when_present(tmp_path: Path) -> None:
    state = base_state(preset_files={"/p.xml": "WAH Proxy"})
    state["projects"][0]["render_presets"] = ["WAH Proxy"]
    job = render_job(tmp_path, preset_file="/p.xml")
    job["render_presets"]["proxy"]["force_import"] = True
    result, fake = run(job, state)
    assert result.status == "completed"
    assert fake.rec.names().count("Resolve.ImportRenderPreset") == 1
    assert step(result, "render").info["preset_imported"] is True


def test_render_output_with_other_extension_is_found(tmp_path: Path) -> None:
    state = base_state(preset_files={"/p.xml": "WAH Proxy"})
    result, fake = run(render_job(tmp_path, preset_file="/p.xml", ext=".mxf"), state)
    fake.rec.world.render_extension = ".mov"
    assert result.status == "completed"
    row = step(result, "render").item("A001C001")
    assert row.output == str(tmp_path / "A001C001.mov")


def test_render_day_timeline_needs_a_timeline(tmp_path: Path) -> None:
    job = base_job(
        [OPEN, IMPORT, {"type": "render", "options": {"preset": "r", "output": "timeline"}}]
    )
    job["render_presets"] = {"r": {"resolve_preset_name": "R"}}
    job["outputs"] = {"r": {"timeline": str(tmp_path / "day.mov")}}
    result, _ = run(job)
    assert "no day timeline" in result.steps[-1].error


def test_render_day_timeline_from_an_earlier_run(tmp_path: Path) -> None:
    state = base_state()
    state["projects"][0] |= {
        "render_presets": ["R"],
        "timelines": [{"name": "D03_2026-12-10"}, {"name": "D03_2026-12-10_v02"}],
    }
    job = base_job([OPEN, {"type": "render", "options": {"preset": "r", "output": "timeline"}}])
    job["render_presets"] = {"r": {"resolve_preset_name": "R"}}
    job["outputs"] = {"r": {"timeline": str(tmp_path / "day.mov")}}
    result, fake = run(job, state)
    assert result.status == "completed"
    assert fake.pm.current is not None
    assert fake.pm.current.render_jobs["job-1"]["timeline"] == "D03_2026-12-10_v02"
    assert fake.rec.violations == []


def render_job(tmp_path: Path, preset_file: str | None, ext: str = ".mov") -> dict[str, Any]:
    job = base_job([OPEN, IMPORT, {"type": "render", "options": {"preset": "proxy"}}])
    job["render_presets"] = {
        "proxy": {"resolve_preset_name": "WAH Proxy", "preset_file": preset_file,
                  "link_as_proxy": True}
    }  # fmt: skip
    job["outputs"] = {"proxy": {"clips": {"A001C001": str(tmp_path / f"A001C001{ext}")}}}
    return job


def test_render_reports_clips_that_were_never_imported(tmp_path: Path) -> None:
    job = render_job(tmp_path, preset_file=None)
    job["recipe"]["steps"] = [OPEN, {"type": "render", "options": {"preset": "proxy"}}]
    result, _ = run(job)
    assert step(result, "render").item("A001C001").status == "failed"
