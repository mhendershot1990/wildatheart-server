"""Every conformance case passes against the fake Resolve."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conformance import CASES, actual_for, load_case

CASE_FILES = sorted(CASES.glob("*.json"))


def test_cases_exist() -> None:
    assert len(CASE_FILES) >= 8


@pytest.mark.parametrize("path", CASE_FILES, ids=[p.stem for p in CASE_FILES])
def test_case(path: Path, tmp_path: Path) -> None:
    expect, actual = actual_for(load_case(path, tmp_path), tmp_path)
    for key in expect:
        assert actual[key] == expect[key], key
