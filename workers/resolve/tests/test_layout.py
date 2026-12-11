from __future__ import annotations

import pytest

from wah_resolve.layout import (
    AUDIO_ONLY,
    VIDEO_ONLY,
    Placeable,
    Track,
    assign_lanes,
    layout_day,
    placeable,
)
from wah_resolve.timecode import parse_rate

R25 = parse_rate("25")
DF30 = parse_rate("29.97 DF")


def clip(clip_id: str, group: str, start: int, length: int = 100) -> Placeable:
    return Placeable(clip_id, group, start, length, length)


def test_placeable_converts_to_timeline_frames() -> None:
    p = placeable("c", "A", ("10:00:00:00", R25, 250), R25)
    assert (p.start, p.length, p.source_frames) == (900000, 250, 250)


def test_placeable_from_other_rate_keeps_source_frames() -> None:
    p = placeable("c", "A", ("01:00:00;00", DF30, 300), R25)
    assert (p.start, p.length, p.source_frames) == (90000, 251, 300)


def test_one_lane_per_group_when_clips_dont_overlap() -> None:
    lanes = assign_lanes([clip("a2", "A", 200), clip("a1", "A", 0), clip("b1", "B", 50)])
    assert [(g, lane, c.id) for g, lane, c in lanes] == [
        ("A", 0, "a1"),
        ("A", 0, "a2"),
        ("B", 0, "b1"),
    ]


def test_back_to_back_clips_share_a_lane() -> None:
    lanes = assign_lanes([clip("a1", "A", 0, 100), clip("a2", "A", 100, 100)])
    assert {lane for _, lane, _ in lanes} == {0}


def test_overlapping_clips_of_one_camera_get_a_second_lane() -> None:
    lanes = assign_lanes([clip("a1", "A", 0, 100), clip("a2", "A", 50), clip("a3", "A", 120)])
    assert [(c.id, lane) for _, lane, c in lanes] == [("a1", 0), ("a2", 1), ("a3", 0)]


def test_layout_one_video_track_per_camera_with_linked_audio() -> None:
    day = layout_day([clip("b1", "B", 900125), clip("a1", "A", 900000)], [], R25)
    assert day.start_frame == 900000
    assert day.start_timecode == "10:00:00:00"
    assert day.tracks == (
        Track("video", 1, "A"),
        Track("video", 2, "B"),
        Track("audio", 1, "A"),
        Track("audio", 2, "B"),
    )
    placed = {(p.id, p.media_type): (p.track.index, p.record_frame) for p in day.placements}
    assert placed == {
        ("a1", VIDEO_ONLY): (1, 900000),
        ("b1", VIDEO_ONLY): (2, 900125),
        ("a1", AUDIO_ONLY): (1, 900000),
        ("b1", AUDIO_ONLY): (2, 900125),
    }
    assert set(day.linked) == {"a1", "b1"}


def test_layout_with_recorders_gives_each_its_own_audio_tracks() -> None:
    video = [clip("a1", "A", 1000)]
    audio = [clip("z1", "Zoom", 900), clip("m1", "MixPre", 950), clip("m2", "MixPre", 990)]
    day = layout_day(video, audio, R25)
    assert day.start_frame == 900
    assert [t for t in day.tracks if t.kind == "audio"] == [
        Track("audio", 1, "MixPre"),
        Track("audio", 2, "MixPre 2"),
        Track("audio", 3, "Zoom"),
    ]
    assert [p.media_type for p in day.placements if p.id == "a1"] == [VIDEO_ONLY]
    assert day.linked == ()


def test_layout_source_range_is_the_whole_clip_inclusive() -> None:
    day = layout_day([clip("a1", "A", 0, 250)], [], R25)
    assert {(p.start_frame, p.end_frame) for p in day.placements} == {(0, 249)}


def test_layout_drop_frame_start_uses_semicolon() -> None:
    day = layout_day([clip("a1", "A", 107892)], [], DF30)
    assert day.start_timecode == "01:00:00;00"


def test_layout_needs_something() -> None:
    with pytest.raises(ValueError, match="nothing"):
        layout_day([], [], R25)
