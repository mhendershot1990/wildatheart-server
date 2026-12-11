"""Run one conformance case (conformance/cases/*.json) against the fake Resolve.

The format is documented in conformance/README.md; the TypeScript plugin runs the same files.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

from tests.fake import build_fake, snapshot
from wah_resolve.results import JobResult
from wah_resolve.runner import run_job
from wah_resolve.session import ResolveSession
from wah_resolve.spec import parse_job

type Json = dict[str, Any]
CASES = Path(__file__).parent.parent / "conformance" / "cases"
OUT = "{out}"


def load_case(path: Path, out_dir: Path) -> Json:
    """The case with "{out}" in its job spec replaced by a real scratch directory."""
    case = json.loads(path.read_text(encoding="utf-8"))
    job_text = json.dumps(case["job"]).replace(OUT, str(out_dir))
    return case | {"job": json.loads(job_text)}


def _ids_by_path(job: Json) -> dict[str, str]:
    clips = [*job.get("clips", []), *job.get("audio_clips", [])]
    return {c["path"]: c["id"] for c in clips}


def _frames(job: Json) -> dict[str, int]:
    """The fake reports each file's length as the spec's duration_frames."""
    clips = [*job.get("clips", []), *job.get("audio_clips", [])]
    return {c["path"]: c["duration_frames"] for c in clips if c.get("duration_frames")}


def run_case(case: Json) -> tuple[JobResult, Json]:
    state = dict(case.get("resolve", {}))
    state["media_frames"] = _frames(case["job"]) | state.get("media_frames", {})
    fake = build_fake(state)
    result = run_job(ResolveSession(fake, sleep=lambda _s: None), parse_job(case["job"]))
    return result, snapshot(fake)


def _to_ids(value: Any, ids: dict[str, str], out_dir: str) -> Any:
    """Clip paths become spec ids and the scratch directory becomes "{out}" again."""
    if isinstance(value, str):
        return ids.get(value, value.replace(out_dir, OUT))
    if isinstance(value, list):
        return [_to_ids(v, ids, out_dir) for v in cast(list[Any], value)]
    if isinstance(value, dict):
        items = cast(dict[str, Any], value).items()
        return {ids.get(k, k): _to_ids(v, ids, out_dir) for k, v in items}
    return value


def flags(result: JobResult) -> dict[str, list[str]]:
    """Each item's flags across all steps, deduplicated and sorted; unflagged items left out."""
    out: dict[str, set[str]] = {}
    for step in result.steps:
        for item in step.items:
            if item.flags:
                out.setdefault(item.id, set()).update(item.flags)
    return {k: sorted(v) for k, v in out.items()}


def normalise(value: Any) -> Any:
    """Lists of strings compare as sets (sorted); everything else keeps its order."""
    if isinstance(value, list):
        items = cast(list[Any], value)
        if all(isinstance(v, str) for v in items):
            return sorted(cast(list[str], items))
        return [normalise(v) for v in items]
    if isinstance(value, dict):
        return {k: normalise(v) for k, v in cast(dict[str, Any], value).items()}
    return value


def actual_for(case: Json, out_dir: Path) -> tuple[Json, Json]:
    """(expected, actual) restricted to the keys the case asserts."""
    result, snap = run_case(case)
    snap = _to_ids(snap, _ids_by_path(case["job"]), str(out_dir))
    snap |= {"status": result.status, "flags": flags(result)}
    expect = dict(case["expect"])
    forbidden = expect.pop("must_not_call", [])
    required = expect.pop("must_call", [])
    actual = {key: snap.get(key) for key in expect}
    expect |= {"violations": [], "forbidden_calls": [], "missing_calls": []}
    actual |= {
        "violations": snap["violations"],
        "forbidden_calls": [c for c in snap["calls"] if c in forbidden],
        "missing_calls": [c for c in required if c not in snap["calls"]],
    }
    return normalise(expect), normalise(actual)
