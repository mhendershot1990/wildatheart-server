"""Shared builders: a base job and fake Resolve taken from conformance case 01."""

from __future__ import annotations

import copy
import json
from typing import Any

from tests.conformance import CASES
from tests.fake import FakeResolve, build_fake
from wah_resolve.results import JobResult
from wah_resolve.runner import run_job
from wah_resolve.session import ResolveSession
from wah_resolve.spec import parse_job

type Json = dict[str, Any]
BASE = json.loads((CASES / "01_two_cameras_one_recorder.json").read_text(encoding="utf-8"))


def base_job(steps: list[Json] | None = None, **changes: Any) -> Json:
    job = copy.deepcopy(BASE["job"])
    if steps is not None:
        job["recipe"] = {"steps": steps}
    return job | changes


def base_state(**changes: Any) -> Json:
    state = copy.deepcopy(BASE["resolve"])
    clips = [*BASE["job"]["clips"], *BASE["job"]["audio_clips"]]
    state["media_frames"] = {c["path"]: c["duration_frames"] for c in clips}
    return state | changes


def run(job: Json, state: Json | None = None) -> tuple[JobResult, FakeResolve]:
    fake = build_fake(base_state() if state is None else state)
    result = run_job(ResolveSession(fake, sleep=lambda _s: None), parse_job(job))
    return result, fake


def step(result: JobResult, name: str) -> Any:
    return next(s for s in result.steps if s.step == name)
