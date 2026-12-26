"""Image sequences: frame files that share a folder, a stem and a frame-number width.

Mirrors wah-copyd's ClipDetector (copy-manager), so the clips here are the ones its
wah-metadata/1 records describe (first frame + `sequence`). Only frame formats are split:
for video, audio and camera stills a trailing number is a clip or photo counter.
"""

import re
from collections import defaultdict
from typing import NamedTuple

from wah_server.models import FileRole
from wah_server.services.clip_grouping.common import (
    DEFAULT_TYPES,
    ClipGroup,
    FileTypes,
    ext,
    folder,
    parts,
)

ARRI_EXTENSIONS = frozenset({"ari", "arx"})
MIN_FRAMES = 3  # fewer stay single files, as in wah-copyd
DOTTED = re.compile(r"^(.+)[._]([0-9]+)$")  # name.0001 / name_0001: separator not in the base
ANY_SEPARATOR = re.compile(r"^(.*[^0-9])([0-9]+)$")  # name]0001: separator stays in the base
RANGE_TOKEN = re.compile(r"[._ -]?\[[0-9]+-[0-9]+\]$")  # NAME.[1183404-1183918]


class SequenceKey(NamedTuple):
    folder: str
    base: str
    ext: str
    width: int


def find_sequences(paths: set[str], extensions: frozenset[str]) -> list[list[str]]:
    """Each sequence's frame paths, in frame order; only groups of at least MIN_FRAMES."""
    groups: dict[SequenceKey, list[tuple[int, str]]] = defaultdict(list)
    for path in paths:
        if ext(path) not in extensions:
            continue
        split = split_frame(path)
        if split is None:
            continue
        base, digits = split
        key = SequenceKey(folder(path), base, ext(path), len(digits))
        groups[key].append((int(digits), path))
    found = [sorted(frames) for frames in groups.values() if len(frames) >= MIN_FRAMES]
    return [[path for _, path in frames] for frames in sorted(found, key=lambda f: f[0][1])]


def split_frame(path: str) -> tuple[str, str] | None:
    """(base, frame digits) of a frame file's stem, or None if it has no frame number."""
    stem = parts(path).stem
    match = DOTTED.match(stem) or ANY_SEPARATOR.match(stem)
    return (match.group(1), match.group(2)) if match else None


def sequence_name(frame: str) -> str:
    """The clip name: the base without a `[first-last]` range token or edge separators."""
    base, _ = split_frame(frame) or (parts(frame).stem, "")
    name = RANGE_TOKEN.sub("", base).strip("._- ")
    return name or base


def stills_sequences(
    paths: set[str], types: FileTypes = DEFAULT_TYPES
) -> tuple[list[ClipGroup], set[str]]:
    """One clip per frame sequence (EXR, DPX, TIFF, DNG, …); its frames are essence."""
    clips = []
    for frames in find_sequences(paths, types.frame):
        members = [(path, FileRole.ESSENCE) for path in frames]
        clips.append(ClipGroup(name=sequence_name(frames[0]), rule="sequence", members=members))
    return clips, set()


def arri(paths: set[str]) -> tuple[list[ClipGroup], set[str]]:
    """One clip per ARRIRAW (.ari/.arx) sequence; other files in its folder are sidecars."""
    clips = []
    for frames in find_sequences(paths, ARRI_EXTENSIONS):
        members = [(path, FileRole.ESSENCE) for path in frames]
        clips.append(ClipGroup(name=sequence_name(frames[0]), rule="arri", members=members))
    _add_folder_sidecars(clips, paths)
    return clips, set()


def _add_folder_sidecars(clips: list[ClipGroup], paths: set[str]) -> None:
    """The clip's folder files (`.xml`, …): all of them when the folder holds one clip, else
    the ones whose name starts with the clip's name."""
    by_folder: dict[str, list[ClipGroup]] = defaultdict(list)
    for clip in clips:
        by_folder[folder(clip.members[0][0])].append(clip)
    claimed = {path for clip in clips for path, _ in clip.members}
    for path in sorted(paths - claimed):
        owners = by_folder.get(folder(path), [])
        if len(owners) > 1:
            owners = [c for c in owners if parts(path).name.startswith(c.name)]
        if len(owners) == 1:
            owners[0].members.append((path, FileRole.SIDECAR))


def frame_range(clip: ClipGroup) -> tuple[int | None, int | None, int | None]:
    """First frame, last frame and frame count of a sequence clip (Nones for other clips)."""
    if clip.rule not in {"sequence", "arri"}:
        return None, None, None
    splits = [split_frame(path) for path, role in clip.members if role is FileRole.ESSENCE]
    numbers = [int(split[1]) for split in splits if split]
    return min(numbers), max(numbers), len(numbers)
