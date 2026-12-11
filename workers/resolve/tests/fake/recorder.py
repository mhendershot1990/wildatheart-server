"""Shared call log and world settings for every object of one fake Resolve."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class World:
    """Facts about the machine outside Resolve's database."""

    frames: dict[str, int] = field(default_factory=lambda: {})  # media length Resolve reports
    missing_files: set[str] = field(default_factory=set[str])
    preset_files: dict[str, str] = field(default_factory=lambda: {})  # preset XML -> preset name
    render_extension: str = ".mov"
    # image-sequence folder -> the File Path Resolve reports for the clip it imports from it
    sequences: dict[str, str] = field(default_factory=lambda: {})


@dataclass
class Recorder:
    world: World = field(default_factory=World)
    calls: list[tuple[str, tuple[Any, ...]]] = field(default_factory=lambda: [])
    violations: list[str] = field(default_factory=lambda: [])

    def call(self, name: str, *args: Any) -> None:
        self.calls.append((name, args))

    def mutate(self, preexisting: bool, what: str) -> None:
        """Record an edit; editing something that existed before the job is a violation."""
        self.call(what)
        if preexisting:
            self.violations.append(what)

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]
