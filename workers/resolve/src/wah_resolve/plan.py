"""Dry-run plan: what a job would do, worked out from the spec alone (no Resolve calls)."""

from __future__ import annotations

from collections import Counter

from wah_resolve.clipinfo import overlaps, selected_audio, span, usable_timecode
from wah_resolve.layout import DayLayout, Placeable, layout_day, placeable
from wah_resolve.naming import render_template
from wah_resolve.spec import AudioClip, Clip, Job, Step
from wah_resolve.steps.build_timeline import parse_options as timeline_options
from wah_resolve.steps.render import parse_options as render_options
from wah_resolve.steps.sync_audio import parse_options as sync_options
from wah_resolve.timecode import FrameRate, parse_rate


def plan_job(job: Job) -> list[str]:
    """Human-readable plan, one line per action; also validates every step's options."""
    lines = [f"job {job.id}: {job.project_code} {job.session} {job.date}"]
    for step in job.steps:
        lines.append(f"- {step.type}")
        lines += [f"    {line}" for line in _plan_step(job, step)]
    return lines


def _plan_step(job: Job, step: Step) -> list[str]:
    if step.type == "open_project":
        return _plan_open(job)
    if step.type == "import":
        folders = sorted({c.folder for c in (*job.clips, *job.audio_clips)})
        return [f"bin {f}" for f in folders]
    if step.type == "sync_audio":
        return _plan_sync(job, step)
    if step.type == "build_timeline":
        return _plan_timeline(job, step)
    return _plan_render(job, step)


def _plan_open(job: Job) -> list[str]:
    ref = job.resolve_project
    if ref.kind == "cloud":
        return [
            f"cloud project {ref.project_name!r} media {ref.cloud_media_path} "
            f"sync {ref.cloud_sync_mode}"
        ]
    where = f"{ref.db_type}:{ref.db_name} /{ref.folder_path}"
    return [f"local project {ref.project_name!r} in {where} (create: {ref.create_if_missing})"]


def _plan_sync(job: Job, step: Step) -> list[str]:
    opts = sync_options(step.options)
    audio_spans = [span(a, a.duration_frames or 0) for a in selected_audio(job)]
    audio = [s for s in audio_spans if s is not None]
    lines = [f"AutoSyncAudio mode {opts.mode}, audio {job.audio_sources}: {len(audio)} audio clips"]
    for clip in job.clips:
        s = span(clip, clip.duration_frames or 0)
        if s is None:
            lines.append(f"{clip.id}: no_timecode")
        elif opts.mode == "timecode" and not any(overlaps(s, a) for a in audio):
            lines.append(f"{clip.id}: no_audio_match")
    return lines


def assumed_rate(job: Job) -> FrameRate:
    """The dry run can't ask Resolve for the timeline rate; assume the commonest clip rate."""
    rates = Counter(c.fps for c in job.clips if c.fps)
    return parse_rate(rates.most_common(1)[0][0]) if rates else parse_rate("24")


def _placeables(clips: list[Clip] | list[AudioClip], rate: FrameRate) -> list[Placeable]:
    out: list[Placeable] = []
    for clip in clips:
        tc = usable_timecode(clip)
        if tc is not None and clip.duration_frames:
            group = clip.camera if isinstance(clip, Clip) else clip.recorder
            out.append(placeable(clip.id, group, (tc[0], tc[1], clip.duration_frames), rate))
    return out


def dry_layout(job: Job) -> DayLayout | None:
    rate = assumed_rate(job)
    video = _placeables(list(job.clips), rate)
    recorders = _placeables(selected_audio(job), rate) if job.audio_sources == "all" else []
    return layout_day(video, recorders, rate) if video or recorders else None


def _plan_timeline(job: Job, step: Step) -> list[str]:
    opts = timeline_options(step.options)
    name = render_template(opts.name_template, job)
    layout = dry_layout(job)
    if layout is None:
        return ["nothing with timecode: no timeline"]
    lines = [
        f"new timeline {name} (or {name}_vNN) in bin {render_template(opts.bin_template, job)}",
        f"start {layout.start_timecode} at assumed {assumed_rate(job)}",
    ]
    lines += [
        f"{p.id}: {p.track.kind} {p.track.index} ({p.track.name}) record {p.record_frame}"
        for p in layout.placements
    ]
    return lines


def _plan_render(job: Job, step: Step) -> list[str]:
    opts = render_options(step.options)
    preset = job.render_presets.get(opts.preset)
    outputs = job.outputs.get(opts.preset)
    if preset is None or outputs is None:
        return [f"preset {opts.preset!r} or its outputs missing"]
    lines = [f"preset {preset.resolve_preset_name!r} (file {preset.preset_file})"]
    if opts.output == "timeline":
        return [*lines, f"day timeline -> {outputs.timeline}"]
    link = " + LinkProxyMedia" if opts.link_as_proxy else ""
    return lines + [
        f"{cid} -> {path}{link}" for cid, path in outputs.clips.items() if opts.takes(cid)
    ]
