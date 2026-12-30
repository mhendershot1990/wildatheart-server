"""What a plan copies where."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator

from wah_server.models import PlanAction, PlanSource, PlanState
from wah_server.schemas.copy_preview import (
    PREVIEW_LINES,
    Clash,
    PlanFiles,
    PlanFolder,
    PlanJob,
    PlanTag,
    Waiting,
)
from wah_server.services.plan_model import TAKEN, Plan, PlannedFile

ACTIONS = {
    PlanState.PLANNED: PlanAction.COPY,
    PlanState.NOT_PLANNED: PlanAction.SKIP,
    PlanState.IN_PLACE: PlanAction.IN_PLACE,
    PlanState.WAITING: PlanAction.WAIT,
}

type FolderKey = tuple[
    PlanAction, str | None, PlanSource | None, str | None, str | None, str | None, bool, str | None
]


def folder_summary(plan: Plan, sizes: dict[str, int]) -> list[PlanFolder]:
    """Files and bytes per action, asset type, workflow and target folder."""
    files: Counter[FolderKey] = Counter()
    size: Counter[FolderKey] = Counter()
    for file in plan.files():
        for key in _folder_keys(file):
            files[key] += 1
            size[key] += sizes[file.path]
    return [
        PlanFolder(
            action=key[0],
            asset_type=key[1],
            source=key[2],
            workflow=key[3],
            path_template=key[4],
            location=key[5],
            on_drive=key[6],
            target_folder=key[7],
            file_count=files[key],
            bytes=size[key],
        )
        for key in sorted(files, key=str)
    ]


def _folder_keys(file: PlannedFile) -> Iterator[FolderKey]:
    """One per folder it goes to; one without a folder for a job that has none for it."""
    decision = file.decision
    tag = file.asset_type.key if file.asset_type else None
    action = ACTIONS[decision.state]
    if not decision.takes:
        yield (action, tag, decision.source, None, None, None, False, None)
    for take in decision.takes:
        what = (action, tag, decision.source, take.workflow)
        if not take.places:
            yield (*what, None, None, False, None)
        for place in take.places + take.drive_places:
            template = place.path_template
            location = None if place.on_drive else template.storage_root.label
            yield (*what, template.key, location, place.on_drive, place.folder)


def job_summary(plan: Plan, sizes: dict[str, int], workflows: Iterable[str]) -> list[PlanJob]:
    """What each picked workflow would take, and what is placed by hand, if anything."""
    jobs = {uuid: PlanJob(workflow=uuid, file_count=0, bytes=0) for uuid in workflows}
    by_hand = PlanJob(workflow=None, file_count=0, bytes=0)
    for file in plan.files():
        for take in file.decision.takes:
            job = jobs.get(take.workflow or "", by_hand)
            job.file_count += 1
            job.bytes += sizes[file.path]
    return [*jobs.values(), *([by_hand] if by_hand.file_count else [])]


def file_summary(plan: Plan) -> list[PlanFiles]:
    """What every file is tagged as and where it goes. A big source's paths would be too many."""
    everything = [file.path for file in plan.files()]
    is_big = len(everything) > PREVIEW_LINES
    alike: dict[tuple[PlanAction, str | None, tuple[str, ...]], list[str]] = defaultdict(list)
    for file in plan.files():
        places = (place for take in file.decision.takes for place in take.places)
        templates = tuple(dict.fromkeys(place.path_template.key for place in places))
        tag = file.asset_type.key if file.asset_type else None
        alike[ACTIONS[file.decision.state], tag, templates].append(file.path)
    return [
        PlanFiles(
            action=action,
            asset_type=tag,
            path_templates=list(templates),
            file_count=len(paths),
            paths=[] if is_big else whole_folders(paths, everything),
        )
        for (action, tag, templates), paths in sorted(alike.items(), key=str)
    ]


def waiting_summary(plan: Plan) -> list[Waiting]:
    """The files no copy job takes, by tag. Clashes are listed on their own."""
    everything = [file.path for file in plan.files()]
    by_type: dict[str | None, list[str]] = defaultdict(list)
    for file in plan.files():
        if file.decision.state is PlanState.WAITING and not file.decision.clash:
            by_type[file.asset_type.key if file.asset_type else None].append(file.path)
    return [
        Waiting(asset_type=key, paths=whole_folders(by_type[key], everything))
        for key in sorted(by_type, key=lambda key: key or "")
    ]


def clash_summary(plan: Plan) -> list[Clash]:
    """The files several workflows want."""
    everything = [file.path for file in plan.files()]
    wanted: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for file in plan.files():
        if file.decision.clash:
            wanted[file.decision.clash].append(file.path)
    return [
        Clash(workflows=list(workflows), paths=whole_folders(paths, everything))
        for workflows, paths in sorted(wanted.items())
    ]


def tag_summary(plan: Plan, sizes: dict[str, int]) -> list[PlanTag]:
    """What each tagged path covers and where it goes, by path."""
    tags: dict[str, PlanTag] = {}
    for file in plan.files():
        path = file.decision.tag_path
        if path is None:
            continue
        tag = tags.setdefault(path, PlanTag(path=path, target_folders=[], file_count=0, bytes=0))
        tag.file_count += 1
        tag.bytes += sizes[file.path]
        for folder in _shown_folders(file):
            if folder not in tag.target_folders:
                tag.target_folders.append(folder)
    return [tags[path] for path in sorted(tags)]


def _shown_folders(file: PlannedFile) -> Iterator[str]:
    """The folders it goes to on locations, with the location's label first."""
    for take in file.decision.takes:
        for place in take.places:
            if place.folder is not None:
                yield f"{place.path_template.storage_root.label}/{place.folder}".rstrip("/")


def untagged_paths(plan: Plan) -> list[str]:
    """What still needs a tag; only a skipped file can do without."""
    files = [f for f in plan.files() if f.decision.state in TAKEN]
    return whole_folders([f.path for f in files if f.asset_type is None], [f.path for f in files])


def whole_folders(paths: Iterable[str], among: Iterable[str]) -> list[str]:
    """These files, but a folder instead when all of its files (of `among`) are in there."""
    paths = list(paths)
    total, inside = _per_folder(among), _per_folder(paths)
    return sorted(
        {next((d for d in parent_folders(path) if inside[d] == total[d]), path) for path in paths}
    )


def _per_folder(paths: Iterable[str]) -> Counter[str]:
    return Counter(folder for path in paths for folder in parent_folders(path))


def parent_folders(path: str) -> Iterator[str]:
    """`a/b/c.mov` → `a`, `a/b`."""
    parts = path.split("/")
    return ("/".join(parts[:i]) for i in range(1, len(parts)))
