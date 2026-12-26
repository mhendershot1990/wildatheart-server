"""render: render with a preset, one file per clip or one per day timeline; link proxies."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from wah_resolve.api import MediaPoolItem, Project, Timeline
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
    Clip,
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

START_TC = "Start TC"  # clip property: the source timecode
DAY = "day_timeline"  # the item id a per-timeline render reports under
OPTIONS = {
    "preset",
    "output",
    "clips",
    "link_as_proxy",
    "name_template",
    "bin_template",
    "poll_seconds",
    "timeout_seconds",
}


@dataclass(frozen=True)
class RenderOptions:
    preset: str
    output: str
    clips: frozenset[str] | None  # per clip: only these; None: every clip
    link_as_proxy: bool
    name_template: str
    bin_template: str
    poll_seconds: float
    timeout_seconds: float

    def takes(self, clip_id: str) -> bool:
        return self.clips is None or clip_id in self.clips


def parse_options(options: Json) -> RenderOptions:
    check_options("render", options, OPTIONS)
    opts = RenderOptions(
        option(options, "preset", ""),
        option(options, "output", "clip"),
        _clips(options),
        option(options, "link_as_proxy", False),
        option(options, "name_template", DEFAULT_NAME),
        option(options, "bin_template", DEFAULT_BIN),
        float(option(options, "poll_seconds", 2.0)),
        float(option(options, "timeout_seconds", 6 * 3600.0)),
    )
    if opts.output not in {"clip", "timeline"}:
        raise SpecError("render: output must be 'clip' or 'timeline'")
    return opts


def _clips(options: Json) -> frozenset[str] | None:
    clips: list[str] | None = options.get("clips")
    return None if clips is None else frozenset(clips)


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
        _finish(project, item_id, job_id, (opts, outputs, state), result)
    return result


type Target = tuple[Project, RenderPreset, RenderOutputs]


def _day_timeline(project: Project, job: Job, opts: RenderOptions, state: JobState) -> Timeline:
    if state.timeline is not None:
        return state.timeline
    name = latest_version(render_template(opts.name_template, job), timeline_names(project))
    timeline = find_timeline(project, name) if name else None
    if timeline is None:
        raise StepError("render: no day timeline (add a build_timeline step)")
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
    """One new render timeline per clip, starting at the clip's own timecode, rendered whole.

    LinkProxyMedia only accepts a proxy whose timecode matches its source clip (checked on
    Resolve 20.2), so clips can't share one timeline."""
    project, preset, outputs = target
    ready = [c for c in job.clips if c.id in outputs.clips and c.id in state.media]
    wanted = [c for c in ready if opts.takes(c.id)]
    if not wanted:
        return {}, False
    imported = load_preset(session, project, preset)
    base = render_template(opts.name_template, job) + "_render"
    bin_path = render_template(opts.bin_template, job)
    queued: dict[str, str] = {}
    for clip in wanted:
        output = outputs.clips[clip.id]
        name = next_version(f"{base}_{Path(output).stem}", timeline_names(project))
        timeline = create_timeline(project, name, bin_path, [])
        _start_at_source(timeline, state.media[clip.id], clip)
        if not project.GetMediaPool().AppendToTimeline([state.media[clip.id]]):
            raise StepError(f"Resolve didn't place {clip.id} on its render timeline")
        queued[clip.id] = add_job(project, output, RenderRange())
    return queued, imported


def _start_at_source(timeline: Timeline, item: MediaPoolItem, clip: Clip) -> None:
    """The render keeps the clip's timecode: Resolve's own reading, else the job's."""
    source = str(item.GetClipProperty(START_TC) or "") or (clip.timecode or "")
    if source and not timeline.SetStartTimecode(source):
        raise StepError(f"Resolve refused start timecode {source} for {clip.id}")


def _finish(
    project: Project,
    item_id: str,
    job_id: str,
    context: tuple[RenderOptions, RenderOutputs, JobState],
    result: StepResult,
) -> None:
    opts, outputs, state = context
    status = job_status(project, job_id)
    if status != COMPLETE:
        result.fail_item(item_id, f"render {status}")
        return
    output = outputs.timeline if item_id == DAY else outputs.clips[item_id]
    written = written_file(output or "")
    row = result.item(item_id)
    row.output = str(written) if written else output
    if not opts.link_as_proxy or item_id == DAY:
        return
    if written is None or not state.media[item_id].LinkProxyMedia(str(written)):
        result.fail_item(item_id, f"rendered but couldn't link proxy {output}")
