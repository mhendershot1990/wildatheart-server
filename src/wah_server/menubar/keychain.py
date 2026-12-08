"""The menubar API key in the login Keychain, via the `security` CLI. Never printed or logged."""

import re
import subprocess

SERVICE = "wah-menubar"
ACCOUNT = "api-key"
KEY_FORMAT = re.compile(r"wah_[0-9a-f]{8}_[A-Za-z0-9_-]+")


def read_api_key() -> str | None:
    result = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-w"],
        capture_output=True,
        text=True,
        check=False,
    )
    key = result.stdout.strip()
    return key if result.returncode == 0 and key else None


def store_api_key(key: str) -> None:
    """Add or update the key. It goes in on stdin (`security -i`) so it never shows in `ps`."""
    if not KEY_FORMAT.fullmatch(key):
        raise ValueError("That doesn't look like a wah API key (wah_<prefix>_<secret>).")
    command = f"add-generic-password -U -s {SERVICE} -a {ACCOUNT} -w {key}\n"
    subprocess.run(
        ["/usr/bin/security", "-i"], input=command, capture_output=True, text=True, check=True
    )
    if read_api_key() != key:
        raise RuntimeError("The key could not be stored in the login Keychain.")
