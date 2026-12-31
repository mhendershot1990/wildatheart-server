"""An asset's folders as a tree, the way Finder shows them."""

from dataclasses import dataclass, field

from wah_server.services.catalog.preview import FolderLine, Folders


@dataclass
class Node:
    name: str
    folders: dict[str, Node] = field(default_factory=dict)
    lines: list[FolderLine] = field(default_factory=list)  # what goes in this folder
    is_starter: bool = False


def folder_trees(folders: Folders) -> dict[str, Node]:
    """A tree for each location; what sits beside its source isn't in one."""
    trees: dict[str, Node] = {}
    for path in folders.starter:
        _folder(trees, folders.location, path).is_starter = True
    for line in folders.lines:
        if line.location:
            _folder(trees, line.location, line.folder).lines.append(line)
    return {location: _shortened(tree) for location, tree in trees.items()}


def _folder(trees: dict[str, Node], location: str, path: str) -> Node:
    node = trees.setdefault(location, Node(""))
    for name in path.split("/"):
        node = node.folders.setdefault(name, Node(name))
    return node


def _shortened(node: Node) -> Node:
    """Folders that only hold one other folder become one line, `2026/2026-03-14_X`."""
    node.folders = {name: _shortened(child) for name, child in node.folders.items()}
    if node.name and len(node.folders) == 1 and not node.lines and not node.is_starter:
        (only,) = node.folders.values()
        only.name = f"{node.name}/{only.name}"
        return only
    return node
