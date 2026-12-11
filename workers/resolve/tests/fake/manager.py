"""Fake project manager (databases, project folders, cloud projects) and the Resolve app."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from tests.fake.project import FakeProject
from tests.fake.recorder import Recorder

CONSTANTS = [
    "CLOUD_SETTING_PROJECT_NAME",
    "CLOUD_SETTING_PROJECT_MEDIA_PATH",
    "CLOUD_SETTING_IS_COLLAB",
    "CLOUD_SETTING_SYNC_MODE",
    "CLOUD_SYNC_NONE",
    "CLOUD_SYNC_PROXY_ONLY",
    "CLOUD_SYNC_PROXY_AND_ORIG",
    "AUDIO_SYNC_MODE",
    "AUDIO_SYNC_CHANNEL_NUMBER",
    "AUDIO_SYNC_RETAIN_EMBEDDED_AUDIO",
    "AUDIO_SYNC_RETAIN_VIDEO_METADATA",
    "AUDIO_SYNC_WAVEFORM",
    "AUDIO_SYNC_TIMECODE",
]
LOCAL_DB = ("Disk", "Local Database")
CHANNEL_CONSTANTS = {"AUDIO_SYNC_CHANNEL_AUTOMATIC": -1, "AUDIO_SYNC_CHANNEL_MIX": -2}


@dataclass
class FakeDatabase:
    folders: set[str] = field(default_factory=lambda: {""})
    projects: dict[tuple[str, str], FakeProject] = field(default_factory=lambda: {})


class FakeProjectManager:
    def __init__(self, rec: Recorder) -> None:
        self.rec = rec
        self.databases: dict[tuple[str, str], FakeDatabase] = {
            ("Disk", "Local Database"): FakeDatabase()
        }
        self.current_db = LOCAL_DB
        self.folder = ""
        self.current: FakeProject | None = None
        self.cloud: dict[str, FakeProject] = {}
        self.cloud_settings: list[dict[Any, Any]] = []
        self.timeline_rate = "24"  # for projects this fake creates

    @property
    def db(self) -> FakeDatabase:
        return self.databases[self.current_db]

    def GetCurrentDatabase(self) -> dict[str, Any]:
        return {"DbType": self.current_db[0], "DbName": self.current_db[1]}

    def SetCurrentDatabase(self, dbInfo: dict[str, str]) -> bool:
        self.rec.call("ProjectManager.SetCurrentDatabase", dict(dbInfo))
        key = (dbInfo["DbType"], dbInfo["DbName"])
        if key not in self.databases:
            return False
        self.current_db, self.current, self.folder = key, None, ""
        return True

    def GotoRootFolder(self) -> bool:
        self.folder = ""
        return True

    def _child(self, name: str) -> str:
        return f"{self.folder}/{name}" if self.folder else name

    def GetFolderListInCurrentFolder(self) -> list[str]:
        prefix = f"{self.folder}/" if self.folder else ""
        children = {f[len(prefix) :].split("/")[0] for f in self.db.folders if f.startswith(prefix)}
        return sorted(c for c in children if c)

    def CreateFolder(self, folderName: str) -> bool:
        self.rec.call("ProjectManager.CreateFolder", self._child(folderName))
        self.db.folders.add(self._child(folderName))
        return True

    def OpenFolder(self, folderName: str) -> bool:
        if self._child(folderName) not in self.db.folders:
            return False
        self.folder = self._child(folderName)
        return True

    def GetProjectListInCurrentFolder(self) -> list[str]:
        return sorted(name for folder, name in self.db.projects if folder == self.folder)

    def LoadProject(self, projectName: str) -> FakeProject | None:
        self.rec.call("ProjectManager.LoadProject", self.folder, projectName)
        self.current = self.db.projects.get((self.folder, projectName))
        return self.current

    def CreateProject(self, projectName: str) -> FakeProject | None:
        self.rec.call("ProjectManager.CreateProject", self.folder, projectName)
        if (self.folder, projectName) in self.db.projects:
            return None
        self.current = FakeProject(projectName, self.rec, self.timeline_rate)
        self.db.projects[(self.folder, projectName)] = self.current
        return self.current

    def LoadCloudProject(self, cloudSettings: dict[Any, Any]) -> FakeProject | None:
        self.rec.call("ProjectManager.LoadCloudProject", dict(cloudSettings))
        self.cloud_settings.append(dict(cloudSettings))
        self.current = self.cloud.get(cloudSettings["CLOUD_SETTING_PROJECT_NAME"])
        return self.current

    def CreateCloudProject(self, cloudSettings: dict[Any, Any]) -> FakeProject | None:
        self.rec.call("ProjectManager.CreateCloudProject", dict(cloudSettings))
        self.cloud_settings.append(dict(cloudSettings))
        name = cloudSettings["CLOUD_SETTING_PROJECT_NAME"]
        self.current = FakeProject(name, self.rec, self.timeline_rate)
        self.cloud[name] = self.current
        return self.current

    def GetCurrentProject(self) -> FakeProject | None:
        return self.current

    def SaveProject(self) -> bool:
        self.rec.call("ProjectManager.SaveProject")
        return self.current is not None


class FakeResolve:
    """In-memory stand-in for the `resolve` object from DaVinciResolveScript.scriptapp."""

    def __init__(self) -> None:
        self.rec = Recorder()
        self.pm = FakeProjectManager(self.rec)
        for name in CONSTANTS:
            setattr(self, name, name)
        for name, value in CHANNEL_CONSTANTS.items():
            setattr(self, name, value)

    def GetProjectManager(self) -> FakeProjectManager:
        return self.pm

    def ImportRenderPreset(self, presetPath: str) -> bool:
        self.rec.call("Resolve.ImportRenderPreset", presetPath)
        name = self.rec.world.preset_files.get(presetPath)
        if name is None or self.pm.current is None:
            return False
        self.pm.current.presets.add(name)
        self.pm.current.loaded_preset = name
        return True

    def GetVersionString(self) -> str:
        return "20.2.0.fake"
