"""Codes and keys that end up in paths lock once a project uses them (dev-docs/02)."""

from wah_server.errors import AppError


def ensure_unused(count: int, what: str) -> None:
    """409 if `count` projects use it: their folders were made with the old name."""
    if count:
        noun = "project" if count == 1 else "projects"
        raise AppError(
            409,
            "code_in_use",
            f"{count} {noun} already use {what}, so it can't change. "
            "Add a new one and archive this one instead.",
            {"projects_using": count},
        )
