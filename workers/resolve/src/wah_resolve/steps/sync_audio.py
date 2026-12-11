"""sync_audio: AutoSyncAudio the day's video against the chosen recorders' audio."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from wah_resolve.api import MediaPoolItem, Settings
from wah_resolve.clipinfo import frames_of, overlaps, selected_audio, span, usable_timecode
from wah_resolve.results import NO_AUDIO_MATCH, NO_TIMECODE, JobState, StepResult
from wah_resolve.session import ResolveSession
from wah_resolve.spec import AudioClip, Clip, Job, Json, SpecError, check_options, option

OPTIONS = {"mode", "channel", "retain_embedded_audio", "retain_video_metadata", "audio_match"}
type Span = tuple[Fraction, Fraction]


@dataclass(frozen=True)
class SyncOptions:
    mode: str
    channel: str | int
    retain_embedded_audio: bool
    retain_video_metadata: bool


def parse_options(options: Json) -> SyncOptions:
    check_options("sync_audio", options, OPTIONS)
    if option(options, "audio_match", "day") not in {"day", "selection"}:
        raise SpecError("sync_audio: audio_match must be 'day' or 'selection'")
    mode = option(options, "mode", "timecode")
    if mode not in {"timecode", "waveform"}:
        raise SpecError("sync_audio: mode must be 'timecode' or 'waveform'")
    channel = options.get("channel", "auto")
    if channel not in {"auto", "mix"} and not isinstance(channel, int):
        raise SpecError("sync_audio: channel must be 'auto', 'mix' or a channel number")
    return SyncOptions(
        mode,
        channel,
        option(options, "retain_embedded_audio", False),
        option(options, "retain_video_metadata", False),
    )


def sync_settings(session: ResolveSession, opts: SyncOptions) -> Settings:
    mode = "AUDIO_SYNC_TIMECODE" if opts.mode == "timecode" else "AUDIO_SYNC_WAVEFORM"
    channel: object = opts.channel
    if opts.channel == "auto":
        channel = session.const("AUDIO_SYNC_CHANNEL_AUTOMATIC")
    elif opts.channel == "mix":
        channel = session.const("AUDIO_SYNC_CHANNEL_MIX")
    return {
        session.const("AUDIO_SYNC_MODE"): session.const(mode),
        session.const("AUDIO_SYNC_CHANNEL_NUMBER"): channel,
        session.const("AUDIO_SYNC_RETAIN_EMBEDDED_AUDIO"): opts.retain_embedded_audio,
        session.const("AUDIO_SYNC_RETAIN_VIDEO_METADATA"): opts.retain_video_metadata,
    }


def _spans[C: (Clip, AudioClip)](clips: list[C], state: JobState) -> list[tuple[C, Span]]:
    out: list[tuple[C, Span]] = []
    for clip in clips:
        item = state.media.get(clip.id)
        frames = frames_of(clip, item)
        s = span(clip, frames or 0) if item is not None else None
        if s is not None:
            out.append((clip, s))
    return out


def sync_audio(session: ResolveSession, job: Job, options: Json, state: JobState) -> StepResult:
    opts = parse_options(options)
    result = StepResult("sync_audio", info={"mode": opts.mode, "audio_sources": job.audio_sources})
    videos = _spans(list(job.clips), state)
    audio = _spans(selected_audio(job), state)
    _flag_no_timecode(result, job)
    matched: list[Clip] = []
    for clip, s in videos:
        if opts.mode == "waveform" or any(overlaps(s, a) for _, a in audio):
            matched.append(clip)
        else:
            result.item(clip.id).flags.append(NO_AUDIO_MATCH)
    if not matched or not audio:
        result.info["synced"] = False
        return result
    items: list[MediaPoolItem] = [state.media[c.id] for c in matched]
    items += [state.media[a.id] for a, _ in audio]
    ok = session.project().GetMediaPool().AutoSyncAudio(items, sync_settings(session, opts))
    result.info["synced"] = bool(ok)
    for clip in matched:
        if not ok:
            result.fail_item(clip.id, "AutoSyncAudio returned False")
        else:
            result.item(clip.id)
    return result


def _flag_no_timecode(result: StepResult, job: Job) -> None:
    for clip in job.clips:
        if usable_timecode(clip) is None:
            result.item(clip.id).flags.append(NO_TIMECODE)
