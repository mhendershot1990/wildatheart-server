"""Fake media pool: clips, bins (folders) and the media pool itself."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from tests.fake.recorder import Recorder

if TYPE_CHECKING:
    from tests.fake.project import FakeProject
    from tests.fake.timeline import FakeTimeline, FakeTimelineItem

AUDIO_EXTENSIONS = {".wav", ".bwf", ".aif", ".aiff", ".mp3"}


@dataclass(eq=False)
class FakeClip:
    path: str
    frames: int | None = None
    preexisting: bool = False
    proxy: str | None = None
    rec: Recorder = field(default_factory=Recorder)

    @property
    def is_audio(self) -> bool:
        return PurePosixPath(self.path).suffix.lower() in AUDIO_EXTENSIONS

    def GetName(self) -> str:
        return PurePosixPath(self.path).name

    def GetClipProperty(self, propertyName: str) -> Any:
        if propertyName == "File Path":
            return self.path
        if propertyName == "Frames":
            return "" if self.frames is None else str(self.frames)
        return ""

    def LinkProxyMedia(self, proxyMediaFilePath: str) -> bool:
        self.rec.call("MediaPoolItem.LinkProxyMedia", self.path, proxyMediaFilePath)
        self.proxy = proxyMediaFilePath
        return True


@dataclass(eq=False)
class FakeFolder:
    name: str
    path: str
    preexisting: bool = False
    clips: list[FakeClip] = field(default_factory=lambda: [])
    subfolders: list[FakeFolder] = field(default_factory=lambda: [])

    def GetName(self) -> str:
        return self.name

    def GetClipList(self) -> list[FakeClip]:
        return list(self.clips)

    def GetSubFolderList(self) -> list[FakeFolder]:
        return list(self.subfolders)

    def walk(self) -> list[FakeFolder]:
        out: list[FakeFolder] = [self]
        for sub in self.subfolders:
            out += sub.walk()
        return out


class FakeMediaPool:
    def __init__(self, project: FakeProject, rec: Recorder) -> None:
        self.project = project
        self.rec = rec
        self.root = FakeFolder("Master", "", preexisting=True)
        self.current = self.root
        self.sync_calls: list[dict[str, Any]] = []

    def GetRootFolder(self) -> FakeFolder:
        return self.root

    def AddSubFolder(self, folder: FakeFolder, name: str) -> FakeFolder | None:
        self.rec.call("MediaPool.AddSubFolder", folder.path, name)
        if any(f.name == name for f in folder.subfolders):
            return None
        path = f"{folder.path}/{name}" if folder.path else name
        created = FakeFolder(name, path)
        folder.subfolders.append(created)
        return created

    def SetCurrentFolder(self, folder: FakeFolder) -> bool:
        self.current = folder
        return True

    def ImportMedia(self, items: list[str]) -> list[FakeClip]:
        self.rec.call("MediaPool.ImportMedia", self.current.path, list(items))
        imported: list[FakeClip] = []
        for path in items:
            if path in self.rec.world.missing_files:
                continue
            reported = self.rec.world.sequences.get(path, path)
            clip = FakeClip(reported, self.rec.world.frames.get(path), rec=self.rec)
            self.current.clips.append(clip)
            imported.append(clip)
        return imported

    def AutoSyncAudio(self, items: list[FakeClip], settings: dict[Any, Any]) -> bool:
        self.rec.call("MediaPool.AutoSyncAudio", [c.path for c in items])
        self.sync_calls.append({"items": [c.path for c in items], "settings": dict(settings)})
        has_video = any(not c.is_audio for c in items)
        return has_video and any(c.is_audio for c in items)

    def CreateEmptyTimeline(self, name: str) -> FakeTimeline | None:
        self.rec.call("MediaPool.CreateEmptyTimeline", name)
        return self.project.add_timeline(name, self.current.path)

    def AppendToTimeline(self, clips: list[Any]) -> list[FakeTimelineItem]:
        timeline = self.project.current_timeline
        if timeline is None:
            return []
        return timeline.append(clips)
