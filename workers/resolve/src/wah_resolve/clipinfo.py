"""Per-clip facts the steps share: usable timecode, length, which audio the day uses."""

from __future__ import annotations

from fractions import Fraction

from wah_resolve.api import MediaPoolItem
from wah_resolve.bins import clip_frames
from wah_resolve.spec import AudioClip, Clip, Job
from wah_resolve.timecode import FrameRate, TimecodeError, label_seconds, parse_rate, tc_to_frames


def usable_timecode(clip: Clip | AudioClip) -> tuple[str, FrameRate] | None:
    """(timecode, rate) if the clip's timecode can place it on a timeline, else None."""
    if not clip.timecode or not clip.fps:
        return None
    try:
        rate = parse_rate(clip.fps)
        tc_to_frames(clip.timecode, rate)
    except TimecodeError:
        return None
    return clip.timecode, rate


def frames_of(clip: Clip | AudioClip, item: MediaPoolItem | None) -> int | None:
    """Length in frames: from the spec, else from Resolve's clip properties."""
    if clip.duration_frames is not None:
        return clip.duration_frames
    return clip_frames(item) if item is not None else None


def selected_audio(job: Job) -> list[AudioClip]:
    """The day's audio the job syncs against: every recorder, or just the primary one."""
    audio = [a for a in job.audio_clips if a.sync]
    if job.audio_sources == "primary":
        return [a for a in audio if a.recorder == job.primary_recorder]
    return audio


def span(clip: Clip | AudioClip, frames: int) -> tuple[Fraction, Fraction] | None:
    """(start, end) in timecode-label seconds, comparable across frame rates."""
    tc = usable_timecode(clip)
    if tc is None:
        return None
    timecode, rate = tc
    start = label_seconds(tc_to_frames(timecode, rate), rate)
    return start, start + Fraction(frames) / rate.fps


def overlaps(a: tuple[Fraction, Fraction], b: tuple[Fraction, Fraction]) -> bool:
    return a[0] < b[1] and b[0] < a[1]
