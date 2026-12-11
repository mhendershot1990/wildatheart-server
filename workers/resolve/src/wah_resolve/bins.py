"""Media pool bins: find or create a bin path, find clips in a bin, import into a bin."""

from __future__ import annotations

from wah_resolve.api import Folder, MediaPool, MediaPoolItem

FILE_PATH = "File Path"  # clip property holding the media's absolute path
FRAMES = "Frames"  # clip property holding the clip's length in frames


def split_bin_path(path: str) -> list[str]:
    return [part for part in path.replace("\\", "/").split("/") if part]


def find_subfolder(folder: Folder, name: str) -> Folder | None:
    return next((f for f in folder.GetSubFolderList() if f.GetName() == name), None)


def ensure_bin(pool: MediaPool, path: str, created: list[str]) -> Folder:
    """The bin at `path` under the media pool root, adding missing levels (noted in `created`)."""
    folder = pool.GetRootFolder()
    walked: list[str] = []
    for name in split_bin_path(path):
        walked.append(name)
        existing = find_subfolder(folder, name)
        if existing is not None:
            folder = existing
            continue
        added = pool.AddSubFolder(folder, name)
        if added is None:
            raise RuntimeError(f"Resolve refused to create bin {'/'.join(walked)}")
        created.append("/".join(walked))
        folder = added
    return folder


def clip_path(item: MediaPoolItem) -> str:
    return str(item.GetClipProperty(FILE_PATH) or "")


def clips_by_path(folder: Folder) -> dict[str, MediaPoolItem]:
    return {clip_path(item): item for item in folder.GetClipList()}


def find_clip(items: dict[str, MediaPoolItem], path: str) -> MediaPoolItem | None:
    """The item for a file, or for an image-sequence folder: Resolve imports a folder holding
    one sequence as one clip whose File Path is a frame-range name inside that folder."""
    if path in items:
        return items[path]
    folder = path.rstrip("/")
    return next((item for p, item in items.items() if p.rpartition("/")[0] == folder), None)


def import_into(pool: MediaPool, folder: Folder, paths: list[str]) -> dict[str, MediaPoolItem]:
    """Import files into `folder`; returns the new items by file path (missing = not imported)."""
    if not paths:
        return {}
    pool.SetCurrentFolder(folder)
    items = pool.ImportMedia(paths) or []
    return {clip_path(item): item for item in items}


def clip_frames(item: MediaPoolItem) -> int | None:
    """Length in frames as Resolve reports it, when the job spec didn't carry one."""
    value = item.GetClipProperty(FRAMES)
    try:
        return int(str(value))
    except ValueError:
        return None
