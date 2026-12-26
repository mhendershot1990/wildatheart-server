"""What a path template's templates turn into, with sample values, and what would go wrong.

Read-only: the admin pages call it to show a path template's result before (and after) saving.
`problems` are what saving would refuse; `warnings` save fine but fail or surprise later.
"""

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import PathType
from wah_server.paths import UnsafePathError, normalize_relative_path
from wah_server.services import storage_roots
from wah_server.services.path_templates import IN_PROJECT
from wah_server.services.path_tokens import field_samples, tool_tokens
from wah_server.services.project_root import project_folder_template
from wah_server.services.project_variables import allowed_names
from wah_server.templates import SAMPLE_VALUES, fill, template_fields

FALLBACK_PROJECT_FOLDER = "Projects/WAH-001"


@dataclass(frozen=True)
class TemplateDraft:
    """A path template's form values, saved or not."""

    type: str
    folder: str
    file_name: str
    storage_root: str


@dataclass(frozen=True)
class Samples:
    """Everything a preview needs from the database, read once per page."""

    values: dict[str, Any]
    allowed: frozenset[str]
    root_labels: dict[str, str]


@dataclass
class Preview:
    root_label: str
    folder: str = ""  # from the top of the root
    filename: str = ""
    used: dict[str, str] = field(default_factory=dict)  # token → its sample value
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def load_samples(db: Session) -> Samples:
    """Sample values for every token, the names allowed, and the storage roots' labels."""
    values: dict[str, Any] = {**SAMPLE_VALUES, **field_samples(db)}
    values["project_path"] = _sample_project_folder(db, values)
    roots = {r.key: r.label for r in storage_roots.list_roots(db, include_archived=True)}
    return Samples(values, allowed_names(db), roots)


def preview_path_template(draft: TemplateDraft, samples: Samples) -> Preview:
    """Fill the draft with the sample values and list what's wrong."""
    result = Preview(samples.root_labels.get(draft.storage_root, draft.storage_root))
    result.folder = _filled(draft.folder, samples, result) or ""
    if draft.file_name:
        result.filename = _filled(draft.file_name, samples, result) or ""
    _check_folder(draft, result)
    _check_file_name(draft, result)
    if draft.type == PathType.COPY:
        _check_copies(draft, result)
    return result


def _filled(template: str, samples: Samples, out: Preview) -> str | None:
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
    out.used.update({n: str(samples.values[n]) for n in sorted(names)})
    try:
        return normalize_relative_path(fill(template, samples.values))
    except UnsafePathError as error:
        out.problems.append(f"“{template}”: {error}")
        return None


def _check_folder(draft: TemplateDraft, out: Preview) -> None:
    if "{version" in draft.folder:
        out.problems.append("{version} can only go in the file name, not the folder.")


def _check_file_name(draft: TemplateDraft, out: Preview) -> None:
    if not draft.file_name:
        return
    if draft.type != PathType.RENDER:
        out.problems.append("Only a render path template has a file name.")
    if "/" in out.filename:
        out.problems.append("The file name can't contain “/”: put folders in the folder.")
    if "{version" not in draft.file_name:
        out.warnings.append(
            "The file name has no {version}, so every file made here gets the same name."
        )


def _check_copies(draft: TemplateDraft, out: Preview) -> None:
    """What would stop an offload that copies here."""
    if draft.folder.split("/")[0] != IN_PROJECT:
        out.warnings.append(
            f"Offloads only copy into the project folder for now: start with {IN_PROJECT}/."
        )
    unknown = sorted(out.used.keys() & tool_tokens())
    if unknown:
        listed = ", ".join(f"{{{n}}}" for n in unknown)
        out.warnings.append(f"Copied files have no {listed}, so copying here will stop.")


def _sample_project_folder(db: Session, values: dict[str, Any]) -> str:
    """The sample project's folder, named as new projects are now."""
    try:
        return normalize_relative_path(fill(project_folder_template(db).folder, values))
    except AppError, UnsafePathError:
        return FALLBACK_PROJECT_FOLDER
