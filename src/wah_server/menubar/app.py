"""The rumps menu bar UI. Thin: what it shows and when it notifies is decided elsewhere."""

import logging
import threading
from dataclasses import fields
from datetime import UTC, datetime

import rumps  # pyright: ignore[reportMissingImports]  # optional "menubar" extra, macOS only
from PyObjCTools import AppHelper  # pyright: ignore[reportMissingImports]  # pyobjc, via rumps

from wah_server.menubar import actions, keychain
from wah_server.menubar.client import ApiError, Client, Poll, UnreachableError, poll, server_url
from wah_server.menubar.display import MenuText, menu_text
from wah_server.menubar.status import ICONS, Status, compute_status, notifications

log = logging.getLogger(__name__)
POLL_SECONDS = 15
LINES = [f.name for f in fields(MenuText)]


class MenuBarApp(rumps.App):
    def __init__(self, client: Client) -> None:
        super().__init__("wah-server", title="⚪", quit_button="Quit")
        self.client = client
        self.status: Status | None = None
        self.lines = {name: rumps.MenuItem("…") for name in LINES}  # no callback: greyed out
        self.menu = [
            *self.lines.values(),
            None,
            rumps.MenuItem("Open admin UI", callback=self.open_admin),
            rumps.MenuItem("Back up now", callback=self.back_up_now),
            rumps.MenuItem("Sync software now", callback=self.sync_software),
            rumps.MenuItem("Show logs", callback=self.show_logs),
            rumps.MenuItem("Restart server…", callback=self.restart_server),
            None,
        ]
        self.timer = rumps.Timer(self.start_poll, POLL_SECONDS)
        self.timer.start()
        self.start_poll(None)

    # Network calls run on a worker thread; results come back to the main (UI) thread.
    def start_poll(self, _sender: object) -> None:
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self) -> None:
        AppHelper.callAfter(self.show, poll(self.client))

    def show(self, result: Poll) -> None:
        now = datetime.now(UTC)
        status = compute_status(result, now, self.status)
        for note in notifications(self.status, status):
            actions.notify(note.title, note.message)
        self.status = status
        self.title = ICONS[status.level]
        text = menu_text(result, status, now)
        for name, item in self.lines.items():
            item.title = getattr(text, name)

    def open_admin(self, _sender: object) -> None:
        actions.open_url(f"{self.client.base_url}/admin")

    def back_up_now(self, _sender: object) -> None:
        threading.Thread(target=self._request_backup, daemon=True).start()

    def _request_backup(self) -> None:
        try:
            self.client.start_backup()
        except (ApiError, UnreachableError) as exc:
            actions.notify("Backup not started", str(exc))
            return
        actions.notify("Backup started", "The menu shows the result within a minute.")

    def sync_software(self, _sender: object) -> None:
        threading.Thread(target=self._request_software_sync, daemon=True).start()

    def _request_software_sync(self) -> None:
        try:
            self.client.start_software_sync()
        except (ApiError, UnreachableError) as exc:
            actions.notify("Software sync not started", str(exc))
            return
        actions.notify("Software sync started", "New builds appear in Admin → Software.")

    def show_logs(self, _sender: object) -> None:
        actions.show_logs()

    def restart_server(self, _sender: object) -> None:
        actions.restart_server()


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    client = Client(server_url(), keychain.read_api_key())
    log.info("Watching %s (API key %s)", client.base_url, "set" if client.api_key else "missing")
    MenuBarApp(client).run()
