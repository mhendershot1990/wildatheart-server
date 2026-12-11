"""The preset cache keeps only files that match the server's sha256."""

import hashlib
from pathlib import Path

import pytest

from tests.fake_server import FakeServer
from wah_resolve.presets import PresetCache, PresetMismatchError


def test_fetch_caches_a_matching_download(tmp_path: Path) -> None:
    server = FakeServer(preset_files={"p1": b"<xml/>"})
    sha = hashlib.sha256(b"<xml/>").hexdigest()
    path = PresetCache(tmp_path).fetch(server, "p1", sha)
    assert path.read_bytes() == b"<xml/>"


def test_fetch_refuses_a_download_that_does_not_match(tmp_path: Path) -> None:
    server = FakeServer(preset_files={"p1": b"<trunc"})
    with pytest.raises(PresetMismatchError):
        PresetCache(tmp_path).fetch(server, "p1", hashlib.sha256(b"<xml/>").hexdigest())
    assert not (tmp_path / "p1.xml").exists()
