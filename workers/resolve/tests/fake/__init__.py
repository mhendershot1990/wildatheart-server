"""In-memory fake of the DaVinci Resolve scripting API surface the worker uses."""

from tests.fake.manager import FakeResolve
from tests.fake.state import build_fake, snapshot

__all__ = ["FakeResolve", "build_fake", "snapshot"]
