from __future__ import annotations

from typing import Any

import pytest

from tests.helpers import base_job, run
from wah_resolve.naming import latest_version, next_version, render_template
from wah_resolve.spec import SpecError, check_options, option, parse_job


def test_parse_base_job() -> None:
    job = parse_job(base_job())
    assert job.resolve_project.kind == "local"
    assert job.resolve_project.cloud_sync_mode == "none"
    assert [c.camera for c in job.clips] == ["A", "A", "B"]
    assert job.audio_clips[0].recorder == "MixPre"
    assert [s.type for s in job.steps] == ["open_project", "import", "sync_audio", "build_timeline"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"recipe": {"steps": [{"type": "transcode"}]}}, "unknown step type"),
        ({"clips": [{"id": "x"}]}, "clip"),
        ({"clips": {}}, "clips must be a list"),
        ({"resolve_project": None}, "resolve_project must be an object"),
        ({"audio_sources": "primary", "primary_recorder": None}, "primary_recorder"),
        ({"unexpected": 1}, "job"),
        ({"render_presets": []}, "render_presets must be an object"),
        ({"outputs": {"p": {"clip": {}}}}, "outputs.p"),
    ],
)
def test_parse_job_rejects(change: dict[str, Any], message: str) -> None:
    with pytest.raises(SpecError, match=message):
        parse_job(base_job() | change)


def test_render_presets_get_their_key() -> None:
    job = parse_job(base_job(render_presets={"proxy": {"resolve_preset_name": "P"}}))
    assert job.render_presets["proxy"].key == "proxy"


def test_option_checks_type_and_unknown_keys() -> None:
    assert option({"a": 2}, "a", 1) == 2
    assert option({}, "a", "x") == "x"
    with pytest.raises(SpecError, match="must be int"):
        option({"a": "2"}, "a", 1)
    with pytest.raises(SpecError, match="unknown options"):
        check_options("s", {"b": 1}, {"a"})


@pytest.mark.parametrize(
    ("step", "options", "message"),
    [
        ("sync_audio", {"mode": "magic"}, "mode"),
        ("sync_audio", {"channel": "left"}, "channel"),
        ("sync_audio", {"audio_match": "roll"}, "audio_match"),
        ("render", {"preset": "p", "output": "reel"}, "output"),
        ("render", {"preset": "nope"}, "unknown preset"),
        ("build_timeline", {"name_template": "{nope}"}, "bad template"),
        ("open_project", {"key": "edit"}, "unknown options"),
    ],
)
def test_bad_step_options_fail_the_step(step: str, options: dict[str, Any], message: str) -> None:

    steps = [{"type": "open_project"}, {"type": "import"}, {"type": step, "options": options}]
    if step == "open_project":
        steps = steps[2:]
    result, _ = run(base_job(steps))
    assert result.status == "failed"
    assert message in result.steps[-1].error


def test_templates() -> None:
    job = parse_job(base_job())
    assert render_template("{session}_{date}", job) == "D03_2026-12-10"
    assert render_template("{project_code}/{job_id}", job) == "CAP/job-01"


def test_versions() -> None:
    assert next_version("D", set()) == "D"
    assert next_version("D", {"D"}) == "D_v02"
    assert next_version("D", {"D", "D_v02", "D_v03"}) == "D_v04"
    assert latest_version("D", set()) is None
    assert latest_version("D", {"D"}) == "D"
    assert latest_version("D", {"D", "D_v02"}) == "D_v02"
