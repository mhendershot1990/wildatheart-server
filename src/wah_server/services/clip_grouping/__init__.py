"""Grouping a source's files into assets — the server's rules are the source of truth.

A card has one main format, detected from its layout. A mixed source (a drive, an old
project) can hold several, and each format's rule claims its own clips. What no format
claims falls through to the generic rule, and what isn't media is an asset per file.
"""

from collections import Counter
from collections.abc import Callable, Iterable

from wah_server.models import CardFormat, FileRole
from wah_server.services.clip_grouping import formats, sequences, whole
from wah_server.services.clip_grouping.common import (
    DEFAULT_TYPES,
    RULE_VERSION,
    ClipGroup,
    FileTypes,
    Grouping,
    ext,
    folder,
    is_system,
    under,
)
from wah_server.services.clip_grouping.formats import is_camera_clip
from wah_server.services.clip_grouping.whole import card_roots, container

__all__ = [
    "DEFAULT_TYPES",
    "RULE_VERSION",
    "ClipGroup",
    "FileTypes",
    "Grouping",
    "card_roots",
    "container",
    "detect_formats",
    "group_files",
    "is_camera_clip",
]

RULES: dict[CardFormat, Callable[[set[str]], formats.Claimed]] = {
    CardFormat.RED: formats.red,
    CardFormat.SONY_XAVC: formats.sony_xavc,
    CardFormat.SONY_XOCN: formats.sony_xocn,
    CardFormat.CANON: formats.canon,
    CardFormat.BRAW: formats.braw,
    CardFormat.ARRI: sequences.arri,
}


def detect_formats(paths: Iterable[str]) -> list[CardFormat]:
    """The camera formats found, from folder layouts and file types; a card's main one first."""
    paths = list(paths)
    checks = [
        (CardFormat.RED, lambda p: folder(p).lower().endswith(".rdc") and ext(p) == "r3d"),
        (CardFormat.SONY_XAVC, lambda p: under(p, "PRIVATE/M4ROOT")),
        (CardFormat.SONY_XOCN, lambda p: under(p, "XDROOT")),
        (CardFormat.CANON, lambda p: ext(p) == "crm" or under(p, "CONTENTS/CLIPS001")),
        (CardFormat.BRAW, lambda p: ext(p) == "braw"),
        (CardFormat.ARRI, lambda p: ext(p) in sequences.ARRI_EXTENSIONS),
    ]
    return [card_format for card_format, matches in checks if any(map(matches, paths))]


def group_files(
    paths: Iterable[str], types: FileTypes = DEFAULT_TYPES, *, mixed: bool = False
) -> Grouping:
    """Every file ends up in exactly one group, or loose. `mixed`: look for every format."""
    paths = set(paths)
    clutter = {p for p in paths if is_system(p, types)}
    remaining = paths - clutter
    clips = whole.packages(remaining)
    remaining -= _members(clips)
    found = detect_formats(remaining)
    applied = found if mixed else found[:1]
    roots = whole.card_roots(remaining)
    loose = dict.fromkeys(clutter, FileRole.SYSTEM)
    for card_format in applied:
        claimed, index = RULES[card_format](remaining)
        clips += claimed
        remaining -= _members(claimed) | index
        loose |= dict.fromkeys(index, FileRole.SYSTEM)
    index = {p for p in remaining if whole.under_root(p, roots) and not _is_media(p, types)}
    loose |= dict.fromkeys(index, FileRole.OTHER)
    clips += _formatless(remaining - index, types)
    _make_names_unique(clips)
    main = applied[0] if len(applied) == 1 else CardFormat.GENERIC
    return Grouping(main.value, clips, loose, clutter, roots)


def _formatless(remaining: set[str], types: FileTypes) -> list[ClipGroup]:
    """Frame sequences first, before generic makes every frame a clip of its own."""
    clips, _ = sequences.stills_sequences(remaining, types)
    media, _ = formats.generic(remaining - _members(clips), types)
    clips += media
    return clips + formats.single_files(remaining - _members(clips))


def _members(clips: list[ClipGroup]) -> set[str]:
    return {path for clip in clips for path, _ in clip.members}


def _is_media(path: str, types: FileTypes) -> bool:
    return ext(path) in types.video | types.audio


def _make_names_unique(clips: list[ClipGroup]) -> None:
    """Names are unique per source: a shared name becomes the path without its extension,
    and with it if that is shared too (IMG_1.jpg next to IMG_1.mov)."""
    for rename in (lambda path: path.rsplit(".", 1)[0], str):
        seen = Counter(clip.name for clip in clips)
        for clip in clips:
            if seen[clip.name] > 1:
                clip.name = rename(whole.whole_path(clip))
