"""Fake timelines and timeline items."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

from tests.fake.media import FakeClip
from tests.fake.recorder import Recorder
from wah_resolve.timecode import parse_rate, tc_to_frames

KINDS = {1: "video", 2: "audio"}


@dataclass(eq=False)
class FakeTimelineItem:
    clip: FakeClip
    kind: str
    track: int
    record: int
    start: int
    end: int  # inclusive source frame
    media_type: int | None

    def GetStart(self) -> int:
        return self.record

    def GetEnd(self) -> int:
        """Exclusive end on the timeline, as Resolve reports it."""
        return self.record + self.end - self.start + 1


@dataclass(eq=False)
class FakeTrack:
    name: str
    items: list[FakeTimelineItem] = field(default_factory=lambda: [])


class FakeTimeline:
    def __init__(self, name: str, bin_path: str, rate: str, rec: Recorder) -> None:
        self.name, self.bin_path, self.rate, self.rec = name, bin_path, rate, rec
        self.preexisting = False
        self.start_timecode = "01:00:00:00"
        self.tracks: dict[str, list[FakeTrack]] = {
            "video": [FakeTrack("V1")],
            "audio": [FakeTrack("A1")],
        }
        self.links: list[list[FakeTimelineItem]] = []

    def _edit(self, what: str) -> None:
        self.rec.mutate(self.preexisting, f"Timeline.{what} on {self.name}")

    def GetName(self) -> str:
        return self.name

    def GetStartFrame(self) -> int:
        return tc_to_frames(self.start_timecode, parse_rate(self.rate))

    def SetStartTimecode(self, timecode: str) -> bool:
        self._edit("SetStartTimecode")
        self.start_timecode = timecode
        return True

    def GetSetting(self, settingName: str) -> Any:
        return self.rate if settingName == "timelineFrameRate" else ""

    def GetTrackCount(self, trackType: str) -> int:
        return len(self.tracks.get(trackType, []))

    def AddTrack(self, trackType: str, subTrackType: str = "mono") -> bool:
        self._edit("AddTrack")
        tracks = self.tracks[trackType]
        tracks.append(FakeTrack(f"{trackType[0].upper()}{len(tracks) + 1}"))
        return True

    def SetTrackName(self, trackType: str, trackIndex: int, name: str) -> bool:
        self._edit("SetTrackName")
        self.tracks[trackType][trackIndex - 1].name = name
        return True

    def SetClipsLinked(self, timelineItems: list[FakeTimelineItem], linked: bool) -> bool:
        self._edit("SetClipsLinked")
        if linked:
            self.links.append(list(timelineItems))
        return True

    def append(self, clips: list[Any]) -> list[FakeTimelineItem]:
        """MediaPool.AppendToTimeline into this (current) timeline."""
        self._edit("AppendToTimeline")
        out: list[FakeTimelineItem] = []
        for clip in clips:
            if isinstance(clip, dict):
                item = self._place_info(cast(dict[str, Any], clip))
            else:
                item = self._place_end(clip)
            if item is None:
                return []
            out.append(item)
        return out

    def _place_end(self, clip: FakeClip) -> FakeTimelineItem | None:
        if clip.frames is None:
            return None
        ends = [i.GetEnd() for i in self.tracks["video"][0].items]
        record = max([self.GetStartFrame(), *ends])
        item = FakeTimelineItem(clip, "video", 1, record, 0, clip.frames - 1, None)
        self.tracks["video"][0].items.append(item)
        return item

    def _place_info(self, info: dict[str, Any]) -> FakeTimelineItem | None:
        media_type = info.get("mediaType")
        kind = KINDS.get(media_type or 1, "video")
        index = int(info.get("trackIndex", 1))
        if index > self.GetTrackCount(kind):
            return None
        item = FakeTimelineItem(
            info["mediaPoolItem"], kind, index, int(info["recordFrame"]),
            int(info["startFrame"]), int(info["endFrame"]), media_type,
        )  # fmt: skip
        track = self.tracks[kind][index - 1]
        if any(_overlap(item, other) for other in track.items):
            return None
        track.items.append(item)
        return item


def _overlap(a: FakeTimelineItem, b: FakeTimelineItem) -> bool:
    return a.GetStart() < b.GetEnd() and b.GetStart() < a.GetEnd()
