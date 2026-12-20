"""What a path profile's templates turn into, with sample values, and what would go wrong.

Read-only: the admin pages call it to show a profile's result before (and after) saving.
`problems` are what saving would refuse; `warnings` save fine but fail or surprise later.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from wah_server.models import PathProfile, ProfileApp, ProfileScope
from wah_server.models.assets import PROJECT_ROOT
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.services import storage_roots
from wah_server.services.path_tokens import field_samples
from wah_server.services.project_variables import allowed_names
from wah_server.templates import (
    OFFLOAD_FIELDS,
    ROOT_FIELDS,
    SAMPLE_VALUES,
    Padded,
    fill,
    template_fields,
)

OCF = "ocf"
FALLBACK_PROJECT_FOLDER = "Projects/WAH-001"


@dataclass(frozen=True)
class ProfileDraft:
    """A profile's form values, saved or not."""

    key: str
    folder_template: str
    filename_template: str
    storage_root: str
    scope: str
    app: str
    version_padding: int = 3


@dataclass(frozen=True)
class Samples:
    """Everything a preview needs from the database, read once per page."""

    values: dict[str, Any]
    allowed: frozenset[str]
    field_names: frozenset[str]
    root_labels: dict[str, str]
    project_folder: str


@dataclass
class Preview:
    root_label: str
    project_folder: str | None  # None: the profile sits directly under its root
    folder: str = ""
    filename: str = ""
    used: dict[str, str] = field(default_factory=dict)  # token → its sample value
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def load_samples(db: Session) -> Samples:
    """Sample values for every token, the names allowed, and the storage roots' labels."""
    fields = field_samples(db)
    values: dict[str, Any] = {**SAMPLE_VALUES, **fields}
    folder = _sample_project_folder(db, values)
    values["project_path"] = folder
    roots = {r.key: r.label for r in storage_roots.list_roots(db, include_archived=True)}
    return Samples(values, allowed_names(db), frozenset(fields), roots, folder)


def preview_profile(draft: ProfileDraft, samples: Samples) -> Preview:
    """Fill the draft's templates with the sample values and list what's wrong."""
    inside = draft.scope == ProfileScope.PROJECT.value
    result = Preview(
        root_label=samples.root_labels.get(draft.storage_root, draft.storage_root),
        project_folder=samples.project_folder if inside else None,
    )
    values = {**samples.values, "version": Padded(1, draft.version_padding)}
    result.folder = _filled(draft.folder_template, values, samples, result) or ""
    if draft.filename_template:
        result.filename = _filled(draft.filename_template, values, samples, result) or ""
        _check_filename(draft, result)
    _check_folder(draft, result)
    _check_reserved(draft, samples, result)
    _check_offloads(draft, samples, result)
    return result


def _filled(template: str, values: dict[str, Any], samples: Samples, out: Preview) -> str | None:
    try:
        names = template_fields(template)
    except UnsafePathError as error:
        out.problems.append(f"“{template}”: {error}")
        return None
    unknown = sorted(names - samples.allowed)
    if unknown:
        listed = ", ".join(f"{{{n}}}" for n in unknown)
        out.problems.append(f"Not a token: {listed}. Check the spelling against the list.")
        return None
    out.used.update({n: str(values[n]) for n in sorted(names)})
    try:
        return normalize_relative_path(fill(template, values))
    except UnsafePathError as error:
        out.problems.append(f"“{template}”: {error}")
        return None


def _check_folder(draft: ProfileDraft, out: Preview) -> None:
    if "{version" in draft.folder_template:
        out.problems.append("{version} can only go in the file name, not the folder.")


def _check_filename(draft: ProfileDraft, out: Preview) -> None:
    if "/" in out.filename:
        out.problems.append("The file name can't contain “/”: put folders in the folder.")
    if "{version" not in draft.filename_template:
        out.warnings.append(
            "The file name has no {version}, so every file made here gets the same name."
        )


def _check_reserved(draft: ProfileDraft, samples: Samples, out: Preview) -> None:
    """The project_root and ocf profiles only know some tokens and have a fixed place."""
    if draft.key == PROJECT_ROOT:
        _only(draft, ROOT_FIELDS | samples.field_names, "A new project's folder", out)
        if draft.scope != ProfileScope.ROOT.value or draft.filename_template:
            out.problems.append(
                "The project folder sits directly under its root and has no file name."
            )
    if draft.key == OCF:
        _only(draft, OFFLOAD_FIELDS | samples.field_names, "Offloads", out)
        if draft.scope != ProfileScope.PROJECT.value:
            out.problems.append("Original camera files must go inside the project folder.")


def _check_offloads(draft: ProfileDraft, samples: Samples, out: Preview) -> None:
    """A launcher profile may be picked for an offload, which knows less than Resolve."""
    if draft.app != ProfileApp.LAUNCHER.value or draft.key == OCF:
        return
    known = OFFLOAD_FIELDS | samples.field_names | {"version"}
    missing = _tokens(draft) - known - {"version"}
    if missing:
        listed = ", ".join(f"{{{n}}}" for n in sorted(missing))
        out.warnings.append(f"Offloads don't know {listed}, so copying a card here will stop.")
    if draft.scope != ProfileScope.PROJECT.value:
        out.warnings.append("Offloads only copy into the project folder; this one is outside.")


def _only(draft: ProfileDraft, known: frozenset[str], who: str, out: Preview) -> None:
    extra = _tokens(draft) - known
    if extra:
        listed = ", ".join(f"{{{n}}}" for n in sorted(extra))
        out.problems.append(f"{who} can't use {listed}: there's no value for it then.")


def _tokens(draft: ProfileDraft) -> set[str]:
    try:
        return template_fields(draft.folder_template) | template_fields(draft.filename_template)
    except UnsafePathError:
        return set()  # already reported by _filled


def _sample_project_folder(db: Session, values: dict[str, Any]) -> str:
    """The global project_root template filled with samples: where a project's files go."""
    template = db.scalar(
        select(PathProfile.folder_template).where(
            PathProfile.key == PROJECT_ROOT, PathProfile.project_id.is_(None)
        )
    )
    if template is None:
        return FALLBACK_PROJECT_FOLDER
    try:
        return normalize_relative_path(fill(template, values))
    except UnsafePathError:
        return FALLBACK_PROJECT_FOLDER
