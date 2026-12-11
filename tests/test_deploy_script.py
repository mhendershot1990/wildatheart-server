"""deploy/deploy.sh against a temp WAH_ROOT, with fake launchctl, sudo, curl, uv and CLI."""

import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
DEPLOY_SH = REPO / "deploy" / "deploy.sh"
BASH = shutil.which("bash") or "/bin/bash"
BACKUP = "2026/12/wah-20261207-120000000-aaaaaa.db.zst"

FAKES = {
    # launchd: "loaded" is a flag file.
    "launchctl": """#!/bin/bash
echo "launchctl $*" >>"$FAKE_DIR/calls.log"
case $1 in
  print) [[ -e "$FAKE_DIR/loaded" ]] ;;
  bootout) rm -f "$FAKE_DIR/loaded" ;;
  bootstrap) touch "$FAKE_DIR/loaded" ;;
esac
""",
    # sudo -u USER cmd...: run cmd as ourselves.
    "sudo": """#!/bin/bash
while [[ $1 != -u ]]; do shift; done
shift 2
exec "$@"
""",
    # /health of whatever release `current` points to, unless marked unhealthy.
    "curl": """#!/bin/bash
[[ -e "$FAKE_DIR/loaded" ]] || exit 7
release=$(basename "$(readlink "$WAH_ROOT/current")")
[[ ! -e "$FAKE_DIR/unhealthy-$release" ]] || exit 22
printf '{"db_ok": true, "version": "%s", "schema_revision": "%s"}' \\
  "${release#v}" "$(cat "$WAH_ROOT/current/fake-head")"
""",
    # uv sync: build a fake .venv with the CLI fakes below.
    "uv": """#!/bin/bash
echo "uv $*" >>"$FAKE_DIR/calls.log"
mkdir -p .venv/bin
ln -sf "$FAKE_PYTHON" .venv/bin/python
cp "$FAKE_DIR/bin/wah-server.tpl" .venv/bin/wah-server
cp "$FAKE_DIR/bin/alembic.tpl" .venv/bin/alembic
""",
    "wah-server.tpl": """#!/bin/bash
release=$(basename "$(cd "$(dirname "$0")/../.." && pwd)")
echo "$release wah-server $*" >>"$FAKE_DIR/calls.log"
[[ ! -e "$FAKE_DIR/fail-$1" ]] || { echo "Backup FAILED: NAS gone"; exit 1; }
if [[ $1 == backup ]]; then echo "Backup OK: %s (10 bytes, sha256 abc…)"; fi
""",
    "alembic.tpl": """#!/bin/bash
root=$(cd "$(dirname "$0")/../.." && pwd)
echo "$(basename "$root") alembic ${*:3}" >>"$FAKE_DIR/calls.log"
if [[ $3 == heads ]]; then echo "$(cat "$root/fake-head") (head)"; fi
""",
}


@dataclass
class Server:
    root: Path
    fake: Path
    tmp: Path
    env: dict[str, str]

    def tarball(self, version: str, head: str) -> Path:
        path = self.tmp / f"wah-server-v{version}.tar.gz"
        files = {
            "pyproject.toml": f'[project]\nname = "wah-server"\nversion = "{version}"\n',
            "fake-head": head,
            "alembic.ini": "[alembic]\n",
        }
        with tarfile.open(path, "w:gz") as tar:
            for name, text in files.items():
                data = text.encode()
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        Path(f"{path}.sha256").write_text(f"{digest}  {path.name}\n")
        return path

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 — our own script, arguments from the test
            [BASH, str(DEPLOY_SH), *args],
            env=self.env,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )

    def install(self, version: str, head: str = "rev_a") -> subprocess.CompletedProcess[str]:
        return self.run("install", f"v{version}", "--tarball", str(self.tarball(version, head)))

    def link(self, name: str) -> str:
        return str((self.root / name).readlink())

    def calls(self) -> list[str]:
        return (self.fake / "calls.log").read_text().splitlines()

    def flag(self, name: str) -> None:
        (self.fake / name).touch()


@pytest.fixture
def server(tmp_path: Path) -> Server:
    fake = tmp_path / "fake"
    (fake / "bin").mkdir(parents=True)
    for name, text in FAKES.items():
        script = fake / "bin" / name
        script.write_text(text % BACKUP if name == "wah-server.tpl" else text)
        script.chmod(0o755)
    env_file = tmp_path / "wah.env"
    env_file.write_text(f'WAH_BACKUP_DIR="{tmp_path / "nas"}"\n')
    root = tmp_path / "opt-wah"
    env = {
        **os.environ,
        "WAH_ROOT": str(root),
        "WAH_LOG_DIR": str(tmp_path / "logs"),
        "WAH_ENV_FILE": str(env_file),
        "WAH_HEALTH_TIMEOUT": "1",
        "WAH_HEALTH_INTERVAL": "0.1",
        "WAH_HEALTH_CACERT": str(tmp_path / "no-such-cert"),
        "WAH_MIN_FREE_MB": "0",
        "WAH_LAUNCHCTL": str(fake / "bin" / "launchctl"),
        "WAH_SUDO": str(fake / "bin" / "sudo"),
        "WAH_CURL": str(fake / "bin" / "curl"),
        "WAH_UV": str(fake / "bin" / "uv"),
        "FAKE_DIR": str(fake),
        "FAKE_PYTHON": sys.executable,
    }
    env.pop("WAH_BACKUP_DIR", None)
    return Server(root=root, fake=fake, tmp=tmp_path, env=env)


@pytest.fixture
def upgraded(server: Server) -> Server:
    """v0.1.0 installed, then v0.2.0 with one new migration."""
    assert server.install("0.1.0").returncode == 0
    result = server.install("0.2.0", head="rev_b")
    assert result.returncode == 0, result.stderr
    return server


def test_first_install_skips_backup_and_starts(server: Server) -> None:
    result = server.install("0.1.0")

    assert result.returncode == 0, result.stderr
    assert server.link("current") == "releases/v0.1.0"
    calls = server.calls()
    assert not any("backup run" in c for c in calls)
    assert "v0.1.0 wah-server migrate" in calls
    assert "uv sync --frozen --no-dev --extra menubar" in calls
    assert "Healthy: version 0.1.0, schema rev_a" in result.stderr


def test_upgrade_backs_up_then_stops_migrates_and_switches(upgraded: Server) -> None:
    calls = upgraded.calls()
    backup = calls.index("v0.2.0 wah-server backup run --kind pre_migration")
    stop = calls.index("launchctl bootout system/com.wildatheart.wah-server", backup)
    migrate = calls.index("v0.2.0 wah-server migrate", stop)
    start = next(i for i, c in enumerate(calls) if i > migrate and "bootstrap" in c)
    assert "v0.2.0 wah-server selfcheck" in calls[start:]

    assert upgraded.link("current") == "releases/v0.2.0"
    assert upgraded.link("previous") == "releases/v0.1.0"
    state = (upgraded.root / "deploy-state" / "v0.2.0").read_text()
    assert f"backup={BACKUP}" in state
    assert "previous=v0.1.0" in state
    log = (upgraded.tmp / "logs" / "deploy.log").read_text()
    assert f"Pre-migration backup: {BACKUP}" in log
    assert "deploy.completed v0.2.0" in log


def test_failed_backup_stops_before_anything_changes(server: Server) -> None:
    assert server.install("0.1.0").returncode == 0
    calls_before = len(server.calls())
    server.flag("fail-backup")

    result = server.install("0.2.0", head="rev_b")

    assert result.returncode == 1
    assert "Pre-migration backup FAILED" in result.stderr
    assert server.link("current") == "releases/v0.1.0"
    new_calls = server.calls()[calls_before:]
    assert not any("bootout" in c or "migrate" in c for c in new_calls)
    assert (server.fake / "loaded").exists()


def test_unhealthy_release_is_rolled_back_with_downgrade(server: Server) -> None:
    assert server.install("0.1.0").returncode == 0
    server.flag("unhealthy-v0.2.0")

    result = server.install("0.2.0", head="rev_b")

    assert result.returncode == 1
    assert "Rolled back to v0.1.0 automatically" in result.stderr
    assert server.link("current") == "releases/v0.1.0"
    calls = server.calls()
    assert "v0.2.0 alembic downgrade rev_a" in calls
    assert not any("restore" in c for c in calls)  # it may have served traffic: keep the data


def test_unhealthy_release_without_migrations_only_switches_back(server: Server) -> None:
    assert server.install("0.1.0").returncode == 0
    server.flag("unhealthy-v0.2.0")

    result = server.install("0.2.0", head="rev_a")

    assert result.returncode == 1
    assert server.link("current") == "releases/v0.1.0"
    assert not any("downgrade" in c or "restore" in c for c in server.calls())


def test_failed_migration_restores_pre_migration_backup(server: Server) -> None:
    assert server.install("0.1.0").returncode == 0
    server.flag("fail-migrate")

    result = server.install("0.2.0", head="rev_b")

    assert result.returncode == 1
    assert server.link("current") == "releases/v0.1.0"
    restore = f"v0.1.0 wah-server restore {server.tmp / 'nas' / BACKUP}"
    assert restore in server.calls()
    assert (server.fake / "loaded").exists()


def test_failed_first_install_has_nothing_to_roll_back(server: Server) -> None:
    server.flag("unhealthy-v0.1.0")

    result = server.install("0.1.0")

    assert result.returncode == 1
    assert "no earlier release to go back to" in result.stderr


def test_bad_checksum_is_refused(server: Server) -> None:
    tarball = server.tarball("0.1.0", "rev_a")
    Path(f"{tarball}.sha256").write_text("0" * 64 + "\n")

    result = server.run("install", "v0.1.0", "--tarball", str(tarball))

    assert result.returncode == 1
    assert "sha256 mismatch" in result.stderr
    assert not (server.root / "current").exists()


def test_tarball_with_wrong_version_is_refused(server: Server) -> None:
    tarball = server.tarball("0.1.0", "rev_a")

    result = server.run("install", "v0.3.0", "--tarball", str(tarball))

    assert result.returncode == 1
    assert "does not contain version 0.3.0" in result.stderr


def test_prune_keeps_the_newest_releases(server: Server) -> None:
    server.env["WAH_KEEP_RELEASES"] = "3"  # production keeps 5; fewer installs keep this fast
    for minor in range(1, 6):
        assert server.install(f"0.{minor}.0").returncode == 0

    releases = sorted(p.name for p in (server.root / "releases").iterdir())
    assert releases == ["v0.3.0", "v0.4.0", "v0.5.0"]
    assert server.link("previous") == "releases/v0.4.0"


def test_prune_never_removes_the_previous_release(server: Server) -> None:
    for minor in range(1, 4):
        assert server.install(f"0.{minor}.0").returncode == 0
    os.utime(server.root / "releases" / "v0.3.0", (0, 0))  # becomes previous, oldest by date
    server.env["WAH_KEEP_RELEASES"] = "1"

    assert server.install("0.4.0").returncode == 0

    releases = sorted(p.name for p in (server.root / "releases").iterdir())
    assert releases == ["v0.3.0", "v0.4.0"]
    assert server.link("previous") == "releases/v0.3.0"


def test_rollback_downgrades_by_default(upgraded: Server) -> None:
    result = upgraded.run("rollback")

    assert result.returncode == 0, result.stderr
    assert upgraded.link("current") == "releases/v0.1.0"
    assert upgraded.link("previous") == "releases/v0.2.0"
    assert "v0.2.0 alembic downgrade rev_a" in upgraded.calls()


def test_rollback_restore_warns_and_restores_backup(upgraded: Server) -> None:
    result = upgraded.run("rollback", "v0.1.0", "--strategy", "restore")

    assert result.returncode == 0, result.stderr
    assert "is LOST" in result.stderr
    assert f"v0.1.0 wah-server restore {upgraded.tmp / 'nas' / BACKUP}" in upgraded.calls()
    assert upgraded.link("current") == "releases/v0.1.0"


def test_rollback_without_schema_change_only_switches(server: Server) -> None:
    assert server.install("0.1.0").returncode == 0
    assert server.install("0.2.0").returncode == 0

    result = server.run("rollback")

    assert result.returncode == 0, result.stderr
    assert "code switch only" in result.stderr
    assert not any("downgrade" in c or "restore" in c for c in server.calls())


def test_rollback_rejects_unknown_release(upgraded: Server) -> None:
    result = upgraded.run("rollback", "v9.9.9")

    assert result.returncode == 1
    assert "not on this machine" in result.stderr


def test_status_shows_releases_and_health(upgraded: Server) -> None:
    result = upgraded.run("status")

    assert result.returncode == 0
    assert "current:  v0.2.0" in result.stdout
    assert "previous: v0.1.0" in result.stdout
    assert '"version": "0.2.0"' in result.stdout


def test_software_sync_runs_the_current_release_as_the_service_user(upgraded: Server) -> None:
    result = upgraded.run("software-sync")

    assert result.returncode == 0, result.stderr
    assert "v0.2.0 wah-server software sync" in upgraded.calls()


@pytest.mark.parametrize(
    "script", sorted([*REPO.glob("deploy/*.sh"), *REPO.glob("deploy/lib/*.sh")]), ids=str
)
def test_shell_syntax(script: Path) -> None:
    result = subprocess.run([BASH, "-n", str(script)], check=False)  # noqa: S603 — repo file
    assert result.returncode == 0
