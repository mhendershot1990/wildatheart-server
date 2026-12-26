"""Run one claimed job: its steps in Resolve (or as a dry-run plan), reported as they go."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from wah_resolve.heartbeat import Heartbeat
from wah_resolve.outputs import Reserved, output_done, reserve
from wah_resolve.plan import plan_job
from wah_resolve.presets import PresetCache, job_presets, remember_imports
from wah_resolve.reporting import Reporter
from wah_resolve.results import JobState, StepResult
from wah_resolve.runner import STOPPING_ERRORS, run_step, save_project
from wah_resolve.server import Json, Server
from wah_resolve.server_job import to_spec
from wah_resolve.session import ResolveSession
from wah_resolve.spec import Job, RenderOutputs, Step
from wah_resolve.steps.render import parse_options

ALLOCATED = "(path from the server)"


@dataclass(frozen=True)
class Run:
    server: Server
    detail: Json  # the claimed job (JobDetail)
    beat: Heartbeat
    reporter: Reporter


def reporter_for(server: Server, detail: Json) -> Reporter:
    items = [item["uuid"] for item in detail["items"]]
    return Reporter(server, detail["uuid"], items, max(len(detail["steps"]), 1))


def run_in_resolve(run: Run, session: ResolveSession, cache: PresetCache) -> str | None:
    """Every step in Resolve; returns the job's error (None when it ran to the end)."""
    job = to_spec(run.detail, job_presets(run.detail, run.server, cache))
    state = JobState()
    rendered: set[int] = set()
    for index, step in enumerate(job.steps):
        run.beat.check()
        run.reporter.started(index)
        job, result, done = _run_one(run, session, (job, index, step), state)
        run.reporter.finished(index, result, done)
        if not result.ok:
            return f"step {index} {step.type}: {result.error}"
        if step.type == "render":
            rendered.add(index)
    remember_imports(run.detail, cache, rendered)
    saved = save_project(session)
    if saved is not None:
        return saved.error
    run.reporter.close_items("completed")
    return None


def _run_one(
    run: Run, session: ResolveSession, where: tuple[Job, int, Step], state: JobState
) -> tuple[Job, StepResult, dict[str, list[Json]]]:
    """One step; a render step first gets its output paths from the server."""
    job, index, step = where
    if step.type != "render":
        return job, run_step(session, job, step, state), {}
    try:
        reserved = reserve(run.server, session, job, (index, step.options), state)
    except STOPPING_ERRORS as exc:
        return job, StepResult(step.type, ok=False, error=str(exc)), {}
    result = run_step(session, reserved.job, step, state)
    return reserved.job, result, _done(reserved, result, index)


def _done(reserved: Reserved, result: StepResult, index: int) -> dict[str, list[Json]]:
    link = parse_options(reserved.job.steps[index].options).link_as_proxy
    return output_done(reserved, result, index, link)


def run_dry(run: Run) -> str | None:
    """The plan only: each step reported `skipped` with its planned actions; Resolve untouched."""
    job = _placeholder_outputs(to_spec(run.detail, job_presets(run.detail, run.server, None)))
    lines = plan_job(job)
    for index, step in enumerate(job.steps):
        run.beat.check()
        run.reporter.skipped(index, "dry run: " + "; ".join(_step_lines(lines, step.type, index)))
    run.reporter.close_items("skipped")
    return None


def _placeholder_outputs(job: Job) -> Job:
    """A dry run reserves nothing; the plan shows where the server would put each render."""
    clips = {clip.id: ALLOCATED for clip in job.clips}
    outputs = {key: RenderOutputs(clips, ALLOCATED) for key in job.render_presets}
    return dataclasses.replace(job, outputs=outputs)


def _step_lines(lines: list[str], step_type: str, index: int) -> list[str]:
    """The plan's indented lines under the index-th `- step` heading."""
    headings = [i for i, line in enumerate(lines) if line.startswith("- ")]
    start = headings[index]
    end = headings[index + 1] if index + 1 < len(headings) else len(lines)
    return [step_type, *(line.strip() for line in lines[start + 1 : end])]
