"""One grouping rule per card format (dev-docs/03 Grouping files into clips).

Each rule takes the paths not yet claimed and returns its clips plus any files it
recognises as card system files. Rules never change a clip's folder structure.
"""

from collections.abc import Callable

from wah_server.models import CardFormat, FileRole
from wah_server.services.clip_grouping.common import (
    DEFAULT_TYPES,
    ClipGroup,
    FileTypes,
    ext,
    folder,
    parts,
    same_stem_sidecars,
    stem,
    under,
)
from wah_server.services.clip_grouping.whole import PACKAGE, card_roots, under_root

Claimed = tuple[list[ClipGroup], set[str]]  # clips, card system files

FILE = "file"  # a document, project file…: an asset, but not a clip
# Camera originals wherever they are, even outside their card's folders.
CAMERA_EXTENSIONS = {
    "r3d": CardFormat.RED,
    "braw": CardFormat.BRAW,
    "crm": CardFormat.CANON,
    "ari": CardFormat.ARRI,
    "arx": CardFormat.ARRI,
}
SONY_SYSTEM_FOLDERS = ("PRIVATE/M4ROOT/THMBNL", "PRIVATE/M4ROOT/SUB", "PRIVATE/M4ROOT/GENERAL")


def red(paths: set[str]) -> Claimed:
    """One clip per .RDC folder; .R3D parts are essence, everything else in it a sidecar."""
    by_folder: dict[str, ClipGroup] = {}
    for path in sorted(paths):
        container = folder(path)
        if not container.lower().endswith(".rdc"):
            continue
        clip = by_folder.setdefault(container, ClipGroup(name=stem(container), rule="red"))
        role = FileRole.ESSENCE if ext(path) == "r3d" else FileRole.SIDECAR
        clip.members.append((path, role))
    return [
        c for c in by_folder.values() if any(r is FileRole.ESSENCE for _, r in c.members)
    ], set()


def sony_xavc(paths: set[str]) -> Claimed:
    """One clip per M4ROOT/CLIP/*.MP4, with its M01.XML; thumbnails etc. are system files."""
    clips = []
    for path in sorted(p for p in paths if under(p, "PRIVATE/M4ROOT/CLIP") and ext(p) == "mp4"):
        clip = ClipGroup(name=stem(path), rule="sony_xavc", members=[(path, FileRole.ESSENCE)])
        clip.members += same_stem_sidecars(path, paths, {"xml"})
        clips.append(clip)
    system = {p for p in paths if any(under(p, f) for f in SONY_SYSTEM_FOLDERS)}
    system |= {
        p
        for p in paths
        if under(p, "PRIVATE/M4ROOT") and parts(p).name.upper() in {"MEDIAPRO.XML", "STATUS.BIN"}
    }
    return clips, system


def sony_xocn(paths: set[str]) -> Claimed:
    """VENICE/BURANO (XDROOT): one clip per .mxf with its same-stem .xml."""
    return _per_file(paths, "sony_xocn", lambda p: under(p, "XDROOT") and ext(p) == "mxf", {"xml"})


def canon(paths: set[str]) -> Claimed:
    """One clip per .CRM, or per XF-AVC CONTENTS/CLIPS001/*.MXF, with .XML/.CPF sidecars."""

    def is_essence(path: str) -> bool:
        return ext(path) == "crm" or (under(path, "CONTENTS/CLIPS001") and ext(path) == "mxf")

    clips, _ = _per_file(paths, "canon", is_essence, {"xml", "cpf"})
    claimed = {p for c in clips for p, _ in c.members}
    roots = {r for r in card_roots(paths) if r.lower().endswith("contents")}
    system = {p for p in paths - claimed if under_root(p, roots)}
    return clips, system


def braw(paths: set[str]) -> Claimed:
    """One clip per .braw with its same-stem .sidecar."""
    return _per_file(paths, "braw", lambda p: ext(p) == "braw", {"sidecar"})


def generic(paths: set[str], types: FileTypes = DEFAULT_TYPES) -> Claimed:
    """One clip per video, audio or still file, and per camera file its own rule didn't claim."""
    clips = []
    for path in sorted(paths):
        kind = ext(path)
        if kind in types.video or kind in CAMERA_EXTENSIONS:
            role = FileRole.ESSENCE
        elif kind in types.audio:
            role = FileRole.AUDIO
        elif kind in types.still:
            role = FileRole.STILL
        else:
            continue
        clips.append(ClipGroup(name=stem(path), rule="generic", members=[(path, role)]))
    return clips, set()


def single_files(paths: set[str]) -> list[ClipGroup]:
    """One group per remaining file, named with its extension."""
    return [
        ClipGroup(name=parts(path).name, rule=FILE, members=[(path, FileRole.OTHER)])
        for path in sorted(paths)
    ]


def camera_format(clip: ClipGroup) -> CardFormat | None:
    """The camera format it was shot in; None if the server doesn't know it."""
    if clip.rule in {f.value for f in CardFormat if f is not CardFormat.GENERIC}:
        return CardFormat(clip.rule)
    if clip.rule == PACKAGE:
        return None  # whatever footage an edit project holds
    return CAMERA_EXTENSIONS.get(ext(clip.members[0][0]))


def _per_file(
    paths: set[str], rule: str, is_essence: Callable[[str], bool], sidecars: set[str]
) -> Claimed:
    clips = []
    for path in sorted(p for p in paths if is_essence(p)):
        clip = ClipGroup(name=stem(path), rule=rule, members=[(path, FileRole.ESSENCE)])
        clip.members += same_stem_sidecars(path, paths, sidecars)
        clips.append(clip)
    return clips, set()
