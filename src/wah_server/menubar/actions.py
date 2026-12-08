"""Things the menu does on the Mac: notifications, opening apps, restarting the server."""

import subprocess

LOG_DIR = "/Library/Logs/WildAtHeart"
SERVER_LABEL = "system/com.wildatheart.wah-server"
# argv is passed separately, so titles and messages never need AppleScript quoting.
NOTIFY_SCRIPT = ["on run argv", "display notification (item 2 of argv) with title (item 1 of argv)"]
RESTART_SCRIPT = (
    f'do shell script "launchctl kickstart -k {SERVER_LABEL}" with administrator privileges'
)


def _osascript(lines: list[str], *args: str) -> list[str]:
    command = ["/usr/bin/osascript"]
    for line in lines:
        command += ["-e", line]
    return command + list(args)


def notify(title: str, message: str) -> None:
    command = _osascript([*NOTIFY_SCRIPT, "end run"], title, message)
    subprocess.Popen(command)


def open_url(url: str) -> None:
    subprocess.Popen(["/usr/bin/open", url])


def show_logs() -> None:
    subprocess.Popen(["/usr/bin/open", "-a", "Console", LOG_DIR])


def restart_server() -> None:
    """macOS asks for an admin password; this is the app's only privileged action."""
    subprocess.Popen(_osascript([RESTART_SCRIPT]))
