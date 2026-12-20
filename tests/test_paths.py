"""Project-relative path normalisation and destination templates."""

import pytest

from wah_server.paths import UnsafePathError, normalize_relative_path


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Projects/WAH-2026-001", "Projects/WAH-2026-001"),
        ("Projects\\WAH-2026-001", "Projects/WAH-2026-001"),
        ("Projects/WAH-2026-001/", "Projects/WAH-2026-001"),
        ("single", "single"),
        ("a/b c/d.mov", "a/b c/d.mov"),
        ("..hidden/x..y", "..hidden/x..y"),
    ],
)
def test_clean_paths_are_normalized(raw: str, expected: str) -> None:
    assert normalize_relative_path(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "/",
        "/Volumes/WAH-MEDIA/Projects",
        "\\\\server\\share\\Projects",
        "C:/Projects",
        "c:Projects",
        "Projects/../etc",
        "..",
        "../Projects",
        "Projects/..",
        "Projects/./x",
        "Projects//x",
        "Projects/ /x",
        "Projects\x00/x",
        "Projects//",
    ],
)
def test_unsafe_paths_are_rejected(raw: str) -> None:
    with pytest.raises(UnsafePathError):
        normalize_relative_path(raw)
