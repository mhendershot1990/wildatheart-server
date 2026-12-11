"""Writing a planned DayLayout into a brand-new Resolve timeline (never an existing one)."""

from __future__ import annotations

from typing import Any

from wah_resolve.api import MediaPool, MediaPoolItem, Project, Timeline, TimelineItem
from wah_resolve.bins import ensure_bin
from wah_resolve.layout import DayLayout, Placement, Track
from wah_resolve.results import StepError
from wah_resolve.timecode import FrameRate, parse_rate

TIMELINE_RATE = "timelineFrameRate"


def project_rate(project: Project) -> FrameRate:
    """The project's timeline rate; Resolve writes drop-frame as e.g. "29.97 DF"."""
    return parse_rate(str(project.GetSetting(TIMELINE_RATE)))


def create_timeline(project: Project, name: str, bin_path: str, created: list[str]) -> Timeline:
    """A new empty timeline named `name` inside the timeline bin, made current."""
    pool = project.GetMediaPool()
    pool.SetCurrentFolder(ensure_bin(pool, bin_path, created))
    timeline = pool.CreateEmptyTimeline(name)
    if timeline is None:
        raise StepError(f"Resolve refused to create timeline {name!r}")
    project.SetCurrentTimeline(timeline)
    return timeline


def add_tracks(timeline: Timeline, tracks: tuple[Track, ...], audio_type: str) -> None:
    """Add tracks up to the layout's highest index per kind, then name them."""
    for kind in ("video", "audio"):
        wanted = max((t.index for t in tracks if t.kind == kind), default=0)
        while timeline.GetTrackCount(kind) < wanted:
            added = (
                timeline.AddTrack(kind, audio_type) if kind == "audio" else timeline.AddTrack(kind)
            )
            if not added:
                raise StepError(f"Resolve refused to add a {kind} track")
    for track in tracks:
        timeline.SetTrackName(track.kind, track.index, track.name)


def clip_info(item: MediaPoolItem, placement: Placement, record_frame: int) -> dict[str, Any]:
    return {
        "mediaPoolItem": item,
        "startFrame": placement.start_frame,
        "endFrame": placement.end_frame,
        "recordFrame": record_frame,
        "trackIndex": placement.track.index,
        "mediaType": placement.media_type,
    }


def place_all(
    pool: MediaPool, timeline: Timeline, layout: DayLayout, media: dict[str, MediaPoolItem]
) -> dict[tuple[str, int], TimelineItem]:
    """Append each placement at its record frame; returns items by (clip id, mediaType)."""
    # Record frames are relative to the timeline start Resolve reports, which keeps us right
    # whether Resolve counts the start timecode in frames or not.
    offset = timeline.GetStartFrame() - layout.start_frame
    placed: dict[tuple[str, int], TimelineItem] = {}
    for p in layout.placements:
        appended = pool.AppendToTimeline([clip_info(media[p.id], p, p.record_frame + offset)])
        if not appended:
            raise StepError(f"Resolve didn't place {p.id} on {p.track.kind} {p.track.index}")
        placed[(p.id, p.media_type)] = appended[0]
    return placed


def link_pairs(
    timeline: Timeline, layout: DayLayout, placed: dict[tuple[str, int], TimelineItem]
) -> None:
    for clip_id in layout.linked:
        video, audio = placed.get((clip_id, 1)), placed.get((clip_id, 2))
        if video is not None and audio is not None:
            timeline.SetClipsLinked([video, audio], True)
