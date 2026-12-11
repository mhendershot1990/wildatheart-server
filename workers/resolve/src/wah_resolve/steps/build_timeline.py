"""build_timeline: one new timeline for the day, every clip at its source timecode."""

from __future__ import annotations

from dataclasses import dataclass

from wah_resolve.clipinfo import frames_of, selected_audio, usable_timecode
from wah_resolve.layout import DayLayout, Placeable, layout_day, placeable
from wah_resolve.naming import next_version, render_template, timeline_names
from wah_resolve.results import NO_TIMECODE, JobState, StepResult
from wah_resolve.session import ResolveSession
from wah_resolve.spec import AudioClip, Clip, Job, Json, check_options, option
from wah_resolve.timecode import FrameRate
from wah_resolve.timeline_write import (
    add_tracks,
    create_timeline,
    link_pairs,
    place_all,
    project_rate,
)

DEFAULT_NAME = "{session}_{date}"
DEFAULT_BIN = "Timelines/{session}"


@dataclass(frozen=True)
class TimelineOptions:
    name_template: str
    bin_template: str
    audio_track_type: str


def parse_options(options: Json) -> TimelineOptions:
    check_options("build_timeline", options, {"name_template", "bin_template", "audio_track_type"})
    return TimelineOptions(
        option(options, "name_template", DEFAULT_NAME),
        option(options, "bin_template", DEFAULT_BIN),
        option(options, "audio_track_type", "stereo"),
    )


def collect(
    clips: list[Clip] | list[AudioClip], state: JobState, rate: FrameRate, result: StepResult
) -> list[Placeable]:
    """Clips that can go on the timeline; the rest are flagged or failed in `result`."""
    out: list[Placeable] = []
    for clip in clips:
        item = state.media.get(clip.id)
        tc = usable_timecode(clip)
        frames = frames_of(clip, item)
        if item is None:
            result.fail_item(clip.id, "not in the media pool (run import first)")
        elif tc is None:
            result.item(clip.id).flags.append(NO_TIMECODE)
            result.item(clip.id).status = "skipped"
        elif not frames:
            result.fail_item(clip.id, "unknown length")
        else:
            group = clip.camera if isinstance(clip, Clip) else clip.recorder
            out.append(placeable(clip.id, group, (tc[0], tc[1], frames), rate))
    return out


def plan_layout(job: Job, state: JobState, rate: FrameRate, result: StepResult) -> DayLayout | None:
    video = collect(list(job.clips), state, rate, result)
    recorders: list[Placeable] = []
    if job.audio_sources == "all":
        recorders = collect(selected_audio(job), state, rate, result)
    if not video and not recorders:
        return None
    return layout_day(video, recorders, rate)


def build_timeline(session: ResolveSession, job: Job, options: Json, state: JobState) -> StepResult:
    opts = parse_options(options)
    project = session.project()
    rate = project_rate(project)
    result = StepResult("build_timeline", info={"timeline_rate": str(rate)})
    layout = plan_layout(job, state, rate, result)
    if layout is None:
        result.info["timeline"] = None
        return result
    name = next_version(render_template(opts.name_template, job), timeline_names(project))
    created: list[str] = []
    timeline = create_timeline(project, name, render_template(opts.bin_template, job), created)
    timeline.SetStartTimecode(layout.start_timecode)
    add_tracks(timeline, layout.tracks, opts.audio_track_type)
    pool = project.GetMediaPool()
    link_pairs(timeline, layout, place_all(pool, timeline, layout, state.media))
    for placement in layout.placements:
        result.item(placement.id)
    state.timeline, state.timeline_name = timeline, name
    result.info |= {"timeline": name, "start_timecode": layout.start_timecode}
    result.info["bins_created"] = created
    return result
