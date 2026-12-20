"""Grouping a card's files into clips — the server's rules are the source of truth.

The card's main format is detected from its layout; files that format's rule doesn't
claim fall through to the generic rule (a sound recorder's WAVs on a camera card).
"""

from collections.abc import Callable
from functools import partial

from wah_server.models import CardFormat, FileRole
from wah_server.services.clip_grouping import formats, sequences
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

__all__ = [
    "DEFAULT_TYPES",
    "RULE_VERSION",
    "ClipGroup",
    "FileTypes",
    "Grouping",
    "detect_format",
    "group_files",
]

RULES: dict[CardFormat, Callable[[set[str]], formats.Claimed]] = {
    CardFormat.RED: formats.red,
    CardFormat.SONY_XAVC: formats.sony_xavc,
    CardFormat.SONY_XOCN: formats.sony_xocn,
    CardFormat.CANON: formats.canon,
    CardFormat.BRAW: formats.braw,
    CardFormat.ARRI: sequences.arri,
}


def detect_format(paths: list[str]) -> CardFormat:
    """The card's main format, from its folder layout and file types."""
    checks = [
        (CardFormat.RED, lambda p: folder(p).lower().endswith(".rdc") and ext(p) == "r3d"),
        (CardFormat.SONY_XAVC, lambda p: under(p, "PRIVATE/M4ROOT")),
        (CardFormat.SONY_XOCN, lambda p: under(p, "XDROOT")),
        (CardFormat.CANON, lambda p: ext(p) == "crm" or under(p, "CONTENTS/CLIPS001")),
        (CardFormat.BRAW, lambda p: ext(p) == "braw"),
        (CardFormat.ARRI, lambda p: ext(p) in sequences.ARRI_EXTENSIONS),
    ]
    for card_format, matches in checks:
        if any(matches(p) for p in paths):
            return card_format
    return CardFormat.GENERIC


def group_files(paths: list[str], types: FileTypes = DEFAULT_TYPES) -> Grouping:
    """Every file ends up in exactly one clip, or loose (system / unknown)."""
    card_format = detect_format(paths)
    system = {p for p in paths if is_system(p, types)}
    remaining = set(paths) - system
    loose = dict.fromkeys(system, FileRole.SYSTEM)
    clips: list[ClipGroup] = []
    rules = [RULES[card_format]] if card_format in RULES else []
    # After the card's own rule: frame sequences claim their files before generic makes every
    # frame a clip of its own.
    fallback = [
        partial(sequences.stills_sequences, types=types),
        partial(formats.generic, types=types),
    ]
    for rule in [*rules, *fallback]:
        found, system = rule(remaining)
        clips += found
        remaining -= {p for c in found for p, _ in c.members} | system
        loose |= dict.fromkeys(system, FileRole.SYSTEM)
    loose |= dict.fromkeys(remaining, FileRole.OTHER)
    _make_names_unique(clips)
    return Grouping(card_format=card_format.value, clips=clips, loose=loose)


def _make_names_unique(clips: list[ClipGroup]) -> None:
    """Clip names are unique per roll; same-named files in different folders use their path."""
    seen: dict[str, int] = {}
    for clip in clips:
        seen[clip.name] = seen.get(clip.name, 0) + 1
    for clip in clips:
        if seen[clip.name] > 1:
            first = clip.members[0][0]
            clip.name = first.rsplit(".", 1)[0]
