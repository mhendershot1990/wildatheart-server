"""render: render with a preset, one file per clip or one per day timeline; link proxies."""

from __future__ import annotations

from dataclasses import dataclass

from wah_resolve.api import Project, Timeline
from wah_resolve.naming import (
    find_timeline,
    latest_version,
    next_version,
    render_template,
    timeline_names,
)
from wah_resolve.render_queue import (
    COMPLETE,
    RenderRange,
    add_job,
    job_status,
    load_preset,
    wait_for,
    written_file,
)
from wah_resolve.results import JobState, StepError, StepResult
from wah_resolve.session import ResolveSession
from wah_resolve.spec import (
    Job,
    Json,
    RenderOutputs,
    RenderPreset,
    SpecError,
    check_options,
    option,
)
from wah_resolve.steps.build_timeline import DEFAULT_BIN, DEFAULT_NAME
from wah_resolve.timeline_write import create_timeline

DAY = "day_timeline"  # the item id a per-timeline render reports under
OPTIONS = {"preset", "output", "name_template", "bin_template", "poll_seconds", "timeout_seconds"}


@dataclass(frozen=True)
class RenderOptions:
    preset: str
    output: str
    name_template: str
    bin_template: str
    poll_seconds: float
    timeout_seconds: float


def parse_options(options: Json) -> RenderOptions:
    check_options("render", options, OPTIONS)
    opts = RenderOptions(
        option(options, "preset", ""),
        option(options, "output", "clip"),
        option(options, "name_template", DEFAULT_NAME),
        option(options, "bin_template", DEFAULT_BIN),
        float(option(options, "poll_seconds", 2.0)),
        float(option(options, "timeout_seconds", 6 * 3600.0)),
    )
    if opts.output not in {"clip", "timeline"}:
        raise SpecError("render: output must be 'clip' or 'timeline'")
    return opts


def _preset_and_outputs(job: Job, key: str) -> tuple[RenderPreset, RenderOutputs]:
    if key not in job.render_presets:
        raise SpecError(f"render: unknown preset {key!r}")
    return job.render_presets[key], job.outputs.get(key, RenderOutputs())


def render(session: ResolveSession, job: Job, options: Json, state: JobState) -> StepResult:
    opts = parse_options(options)
    preset, outputs = _preset_and_outputs(job, opts.preset)
    project = session.project()
    result = StepResult("render", info={"preset": preset.key, "output": opts.output})
    for clip_id in outputs.clips:
        if clip_id not in state.media:
            result.fail_item(clip_id, "not in the media pool (run import first)")
    queue = _queue_day if opts.output == "timeline" else _queue_clips
    queued, imported = queue(session, job, (project, preset, outputs), opts, state)
    result.info["preset_imported"] = imported
    if queued:
        project.StartRendering(list(queued.values()))
        wait_for(session, project, opts.poll_seconds, opts.timeout_seconds)
    for item_id, job_id in queued.items():
        _finish(project, item_id, job_id, (preset, outputs, state), result)
    return result


type Target = tuple[Project, RenderPreset, RenderOutputs]


def _day_timeline(project: Project, job: Job, opts: RenderOptions, state: JobState) -> Timeline:
    if state.timeline is not None:
        return state.timeline
    name = latest_version(render_template(opts.name_template, job), timeline_names(project))
    timeline = find_timeline(project, name) if name else None
    if timeline is None:
        raise StepError("render: no day timeline (add build_timeline to the recipe)")
    return timeline


def _queue_day(
    session: ResolveSession, job: Job, target: Target, opts: RenderOptions, state: JobState
) -> tuple[dict[str, str], bool]:
    project, preset, outputs = target
    if not outputs.timeline:
        raise SpecError(f"render: outputs.{preset.key}.timeline is missing")
    project.SetCurrentTimeline(_day_timeline(project, job, opts, state))
    imported = load_preset(session, project, preset)
    return {DAY: add_job(project, outputs.timeline, RenderRange())}, imported


def _queue_clips(
    session: ResolveSession, job: Job, target: Target, opts: RenderOptions, state: JobState
) -> tuple[dict[str, str], bool]:
    """Lay the clips end to end on a new render timeline, then one marked render per clip."""
    project, preset, outputs = target
    wanted = [c for c in job.clips if c.id in outputs.clips and c.id in state.media]
    if not wanted:
        return {}, False
    base = render_template(opts.name_template, job) + "_render"
    name = next_version(base, timeline_names(project))
    create_timeline(project, name, render_template(opts.bin_template, job), [])
    pool = project.GetMediaPool()
    ranges: dict[str, RenderRange] = {}
    for clip in wanted:
        placed = pool.AppendToTimeline([state.media[clip.id]])
        if not placed:
            raise StepError(f"Resolve didn't place {clip.id} on the render timeline")
        ranges[clip.id] = RenderRange(placed[0].GetStart(), placed[0].GetEnd() - 1)
    imported = load_preset(session, project, preset)
    return {cid: add_job(project, outputs.clips[cid], r) for cid, r in ranges.items()}, imported


def _finish(
    project: Project,
    item_id: str,
    job_id: str,
    context: tuple[RenderPreset, RenderOutputs, JobState],
    result: StepResult,
) -> None:
    preset, outputs, state = context
    status = job_status(project, job_id)
    if status != COMPLETE:
        result.fail_item(item_id, f"render {status}")
        return
    output = outputs.timeline if item_id == DAY else outputs.clips[item_id]
    written = written_file(output or "")
    row = result.item(item_id)
    row.output = str(written) if written else output
    if not preset.link_as_proxy or item_id == DAY:
        return
    if written is None or not state.media[item_id].LinkProxyMedia(str(written)):
        result.fail_item(item_id, f"rendered but couldn't link proxy {output}")
