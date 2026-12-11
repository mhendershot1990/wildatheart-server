"""Pure day-timeline layout: which clip goes on which track at which record frame.

All frames here are at the timeline's rate and absolute (frames since 00:00:00:00), which is
what Resolve's recordFrame and Timeline.GetStartFrame() use once the start timecode is set.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from wah_resolve.timecode import FrameRate, duration_at, frames_to_tc, retime, tc_to_frames

VIDEO_ONLY = 1
AUDIO_ONLY = 2


@dataclass(frozen=True)
class Placeable:
    """A clip with usable timecode, already converted to timeline frames."""

    id: str
    group: str  # camera for video, recorder for audio
    start: int
    length: int
    source_frames: int


@dataclass(frozen=True)
class Track:
    kind: Literal["video", "audio"]
    index: int
    name: str


@dataclass(frozen=True)
class Placement:
    id: str
    track: Track
    media_type: int
    record_frame: int
    start_frame: int
    end_frame: int


@dataclass(frozen=True)
class DayLayout:
    start_frame: int
    start_timecode: str
    tracks: tuple[Track, ...]
    placements: tuple[Placement, ...]
    linked: tuple[str, ...]  # clip ids whose video and audio placements get linked


def placeable(
    clip_id: str, group: str, source: tuple[str, FrameRate, int], timeline_rate: FrameRate
) -> Placeable:
    """Convert (timecode, rate, frames) at the clip's rate into timeline frames."""
    timecode, rate, frames = source
    start = retime(tc_to_frames(timecode, rate), rate, timeline_rate)
    return Placeable(clip_id, group, start, duration_at(frames, rate, timeline_rate), frames)


def assign_lanes(clips: list[Placeable]) -> list[tuple[str, int, Placeable]]:
    """(group, lane, clip): one lane per group unless that group's clips overlap."""
    out: list[tuple[str, int, Placeable]] = []
    for group in sorted({c.group for c in clips}):
        lane_ends: list[int] = []
        for clip in sorted((c for c in clips if c.group == group), key=lambda c: (c.start, c.id)):
            lane = next((i for i, end in enumerate(lane_ends) if end <= clip.start), None)
            if lane is None:
                lane = len(lane_ends)
                lane_ends.append(0)
            lane_ends[lane] = clip.start + clip.length
            out.append((group, lane, clip))
    return out


def _tracks(
    kind: Literal["video", "audio"], lanes: list[tuple[str, int, Placeable]]
) -> dict[tuple[str, int], Track]:
    keys = sorted({(group, lane) for group, lane, _ in lanes})
    return {
        key: Track(kind, i + 1, key[0] if key[1] == 0 else f"{key[0]} {key[1] + 1}")
        for i, key in enumerate(keys)
    }


def _place(clip: Placeable, track: Track, media_type: int) -> Placement:
    return Placement(clip.id, track, media_type, clip.start, 0, clip.source_frames - 1)


def layout_day(
    video: list[Placeable], recorders: list[Placeable], timeline_rate: FrameRate
) -> DayLayout:
    """Lay out one shoot day.

    Video goes on one track per camera (video only). If `recorders` is empty, each video's own
    audio (the synced audio after AutoSyncAudio) goes on the audio track with the same index and
    is linked to it; otherwise each recorder's clips get their own audio tracks.
    """
    everything = video + recorders
    if not everything:
        raise ValueError("nothing to lay out")
    start = min(c.start for c in everything)
    video_lanes = assign_lanes(video)
    video_tracks = _tracks("video", video_lanes)
    placements = [_place(c, video_tracks[(g, ln)], VIDEO_ONLY) for g, ln, c in video_lanes]
    linked: list[str] = []
    if recorders:
        audio_lanes = assign_lanes(recorders)
        audio_tracks = _tracks("audio", audio_lanes)
        placements += [_place(c, audio_tracks[(g, ln)], AUDIO_ONLY) for g, ln, c in audio_lanes]
    else:
        audio_tracks = {k: Track("audio", t.index, t.name) for k, t in video_tracks.items()}
        placements += [_place(c, audio_tracks[(g, ln)], AUDIO_ONLY) for g, ln, c in video_lanes]
        linked = [c.id for _, _, c in video_lanes]
    tracks = tuple(video_tracks.values()) + tuple(audio_tracks.values())
    return DayLayout(
        start, frames_to_tc(start, timeline_rate), tracks, tuple(placements), tuple(linked)
    )
