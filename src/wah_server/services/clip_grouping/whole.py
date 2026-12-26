"""Folders that must stay in one piece: card layouts, clip folders, frames and Mac packages."""

from collections import defaultdict
from collections.abc import Iterable

from wah_server.models import FileRole
from wah_server.services.clip_grouping.common import ClipGroup

# Folders that define a camera card. The first one is the top of what stays together.
CARD_LAYOUTS = (("private", "m4root"), ("xdroot",), ("contents", "clips001"))
RED_CARD = ".rdm"  # a RED card's top folder ends in this
# Folders macOS shows as a single file; taken apart, they no longer open.
PACKAGE_EXTENSIONS = (
    ".fcpbundle",
    ".dra",
    ".imovielibrary",
    ".photoslibrary",
    ".logicx",
    ".band",
    ".app",
    ".bundle",
    ".rtfd",
)
PACKAGE = "package"
# Clips made of everything in one folder.
FOLDER_RULES = {"red", "arri", "sequence"}


def parent(path: str) -> str:
    """`a/b/c.mov` → `a/b`; "" at the top."""
    return path.rpartition("/")[0]


def packages(paths: set[str]) -> list[ClipGroup]:
    """One group per Mac package (the outermost one), with everything in it."""
    members: dict[str, list[tuple[str, FileRole]]] = defaultdict(list)
    for path in sorted(paths):
        top = _package_top(path)
        if top is not None:
            members[top].append((path, FileRole.OTHER))
    return [
        ClipGroup(name=top.rsplit("/", 1)[-1], rule=PACKAGE, members=files)
        for top, files in members.items()
    ]


def whole_path(group: ClipGroup) -> str:
    """The group's path: the package folder, else its first file."""
    first = group.members[0][0]
    return _package_top(first) or first


def card_roots(paths: Iterable[str]) -> set[str]:
    """The top folder of every card layout found, e.g. `CamA/PRIVATE`."""
    return {root for path in paths if (root := _card_root(path)) is not None}


def under_root(path: str, roots: set[str]) -> str | None:
    """The card layout's top folder that holds `path`."""
    folder = parent(path)
    while folder:
        if folder in roots:
            return folder
        folder = parent(folder)
    return None


def container(path: str, rule: str, roots: set[str]) -> str:
    """The folder holding what must stay together: `path` itself, or the folder it needs."""
    top = _package_top(path) or under_root(path, roots)
    if top is None and rule in FOLDER_RULES:
        top = parent(path)
    return parent(top or path)


def _package_top(path: str) -> str | None:
    folders = path.split("/")[:-1]
    for i, name in enumerate(folders, start=1):
        if name.lower().endswith(PACKAGE_EXTENSIONS):
            return "/".join(folders[:i])
    return None


def _card_root(path: str) -> str | None:
    folders = path.split("/")[:-1]
    lowered = [name.lower() for name in folders]
    for i in range(len(folders)):
        if lowered[i].endswith(RED_CARD) or any(
            tuple(lowered[i : i + len(names)]) == names for names in CARD_LAYOUTS
        ):
            return "/".join(folders[: i + 1])
    return None
