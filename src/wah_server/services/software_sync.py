"""`software sync`: pull new GitHub releases onto the NAS (dev-docs/07 Software distribution).

Nothing slow happens inside a write transaction: versions are read first, builds are
downloaded and checked on disk, and only then recorded in one short transaction.
"""

import hashlib
import json
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from wah_server.auth.principal import Actor
from wah_server.config import Settings, get_settings
from wah_server.db.engine import transaction
from wah_server.errors import AppError
from wah_server.models import SoftwarePackage
from wah_server.services import software
from wah_server.services.github_releases import GitHubReleases, Release, ReleaseSource

DEFAULT_MIN_SERVER_API = "1.0"
log = logging.getLogger(__name__)


class SyncError(Exception):
    """One release couldn't be imported (missing asset, bad checksum …)."""


@dataclass
class SyncReport:
    added: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def read_token(settings: Settings) -> str:
    """WAH_GITHUB_TOKEN, else the token file next to the database."""
    if settings.github_token:
        return settings.github_token
    path = settings.github_token_path
    if not path.exists():
        raise AppError(409, "github_token_missing", "Run `wah-server software set-token` first.")
    return path.read_text().strip()


def store_token(settings: Settings, token: str) -> None:
    """Write the token file, readable by the service user only."""
    path = settings.github_token_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token.strip() + "\n")
    path.chmod(0o600)


def sync_in_background(actor: Actor) -> None:
    """For the API/admin "sync now": runs after the response, so failures are logged."""
    try:
        report = run_sync(get_settings(), actor)
    except Exception:
        log.exception("software sync failed")
        return
    log.info("software sync: added %s, errors %s", report.added, report.errors)


def check_ready(settings: Settings) -> None:
    """The NAS folder and a token are configured (raises 409 otherwise)."""
    _software_dir(settings)
    read_token(settings)


def run_sync(settings: Settings, actor: Actor, source: ReleaseSource | None = None) -> SyncReport:
    """Download every new release of each configured package, then record them."""
    root = _software_dir(settings)
    source = source or GitHubReleases(read_token(settings), settings.github_api_url)
    with transaction(write=False) as db:
        known = software.known_versions(db)
    report, imported = SyncReport(), []
    for package, repo in _repos(settings):
        for release in source.releases(repo):
            if (package, release.version) in known:
                continue
            try:
                imported.append(_fetch(source, root, package, release))
                report.added.append(f"{package.value} {release.version}")
            except (SyncError, OSError) as error:
                report.errors.append(f"{package.value} {release.version}: {error}")
    if imported:
        with transaction(write=True) as db:
            software.record(db, actor, imported)
    return report


def _fetch(
    source: ReleaseSource, root: Path, package: SoftwarePackage, release: Release
) -> software.Imported:
    """Download into .incoming-*, verify, then rename into place: never half a build on the NAS."""
    archive = next((n for n in sorted(release.assets) if n.endswith(".zip")), None)
    if archive is None or f"{archive}.sha256" not in release.assets:
        raise SyncError("no .zip with a matching .sha256 in the release")
    incoming = root / package.value / f".incoming-{release.version}"
    shutil.rmtree(incoming, ignore_errors=True)
    incoming.mkdir(parents=True)
    try:
        source.download(release.assets[archive], incoming / archive)
        source.download(release.assets[f"{archive}.sha256"], incoming / f"{archive}.sha256")
        expected = (incoming / f"{archive}.sha256").read_text().split()[0].lower()
        actual = _sha256(incoming / archive)
        if actual != expected:
            raise SyncError(f"checksum mismatch (expected {expected[:12]}…, got {actual[:12]}…)")
        min_api = _min_server_api(source, release, incoming)
    except Exception:
        shutil.rmtree(incoming, ignore_errors=True)
        raise
    final = root / package.value / release.version
    shutil.rmtree(final, ignore_errors=True)
    incoming.rename(final)
    return software.Imported(
        package=package,
        version=release.version,
        artifact_name=archive,
        nas_relative_path=f"{package.value}/{release.version}/{archive}",
        sha256=actual,
        size_bytes=(final / archive).stat().st_size,
        min_server_api=min_api,
    )


def _min_server_api(source: ReleaseSource, release: Release, folder: Path) -> str:
    if "release.json" not in release.assets:
        return DEFAULT_MIN_SERVER_API
    source.download(release.assets["release.json"], folder / "release.json")
    data = json.loads((folder / "release.json").read_text())
    return str(data.get("min_server_api", DEFAULT_MIN_SERVER_API))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _software_dir(settings: Settings) -> Path:
    if settings.software_dir is None:
        raise AppError(409, "software_dir_not_set", "Set WAH_SOFTWARE_DIR to the NAS folder.")
    settings.software_dir.mkdir(parents=True, exist_ok=True)
    return settings.software_dir


def _repos(settings: Settings) -> list[tuple[SoftwarePackage, str]]:
    pairs = [
        (SoftwarePackage.LAUNCHER, settings.software_launcher_repo),
        (SoftwarePackage.RESOLVE_PLUGIN, settings.software_plugin_repo),
    ]
    return [(package, repo) for package, repo in pairs if repo]
