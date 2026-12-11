"""wah-menubar: server status in the macOS menu bar (dev-docs/01 Menu bar app).

`wah-menubar` runs the app; `wah-menubar install` sets it up to start at login.
rumps is only imported by `app`, and only when the app runs, so the rest of this package
(and its tests) work without the optional "menubar" extra.
"""

import argparse


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wah-menubar", description=__doc__)
    parser.add_argument("command", nargs="?", choices=["install"], help="set up the app")
    args = parser.parse_args(argv)
    if args.command == "install":
        from wah_server.menubar.install import install

        return install()
    from wah_server.menubar.app import run

    run()
    return 0
