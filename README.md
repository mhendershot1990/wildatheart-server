# wah-server

Central API and SQLite database for the Wild at Heart media pipeline. Design: [`../dev-docs/`](../dev-docs/README.md). Code rules: [`CLAUDE.md`](CLAUDE.md).

## Develop

Requires [uv](https://docs.astral.sh/uv/) (the pinned version in `pyproject.toml`); uv installs the pinned Python.

```bash
uv sync                                   # install exactly what uv.lock says
uv run wah-server migrate                 # create/upgrade var/wah.db
uv run wah-server create-admin --username you
uv run wah-server serve                   # admin pages: http://127.0.0.1:8000/admin
                                          # API docs:    http://127.0.0.1:8000/api/v1/docs
```

The schema is one baseline migration. A database made before it can't be upgraded: delete it and run `migrate` (or `dev-seed`) again.

### Quick start: a ready-to-test local setup

One command wipes the dev database and seeds everything the local test plan ([`../dev-docs/12`](../dev-docs/12-local-test-plan.md)) needs: the example playbook, admin `marshall` (password `wah-dev-seed-password`, no forced change), this Mac as a render-node workstation with test mounts (`NAS`, `LUCID`, `ARCHIVE` next to the DB), the test project `CAP` "WAH Test" with its folders on disk and a local Resolve project, and API keys for the copy agent and the Resolve worker, both bound to this Mac.

```bash
export WAH_DB_PATH=/tmp/wah-test/wah.db
uv run wah-server dev-seed                # prints the IDs and keys as `export` lines
uv run wah-server serve
```

It refuses a database outside `/tmp` (unless `--force`), production settings, and a running server (stop it first). Options: `--username`, `--password`, `--root DIR` (test mounts; default the DB folder). Never run it against a real database.

## Check before pushing (CI runs the same)

```bash
uv run pytest --cov=wah_server
uv run ruff check . && uv run ruff format --check .
uv run pyright
python3 scripts/check_size.py
```

## Admin CLI

| Command | What it does |
|---|---|
| `wah-server migrate` | Upgrade the schema to the latest migration |
| `wah-server create-admin --username U` | First admin (prompts for password; must change it at first login) |
| `wah-server reset-password U` | Emergency: prints a temporary password, logs the user out everywhere |
| `wah-server backup run [--kind manual]` | Snapshot → verify → compress → copy to `WAH_BACKUP_DIR` → prune |
| `wah-server backup list` / `prune` | Show / apply retention |
| `wah-server restore FILE --test` | Verify a backup and compare row counts; touches nothing |
| `wah-server restore FILE` | Swap a backup in (server must be stopped; old DB is kept) |
| `wah-server pipeline export > pipeline.yaml` | The studio's setup as YAML: asset types, storage roots, project fields, automatic tags, studio-wide path templates, render presets and workflows |
| `wah-server pipeline import FILE [--dry-run] [--archive-missing]` | Apply such a file: idempotent by key, never deletes, one transaction. Example: [`examples/pipeline/wah-playbook-v1.yaml`](examples/pipeline/wah-playbook-v1.yaml) (not loaded by default) |
| `wah-server schema check FILE` | List what a studio's `schema.yml` would change, without changing anything |
| `wah-server schema load FILE` | Back up the database and start using the `schema.yml`, for the generic asset system under `/api/v2` (being built beside today's). Examples: [`examples/schema/`](examples/schema/) |
| `wah-server dev-seed [--force]` | Development: wipe the DB under `/tmp` and seed a ready-to-test setup (see Quick start) |
| `wah-server selfcheck` | Database, schema, permissions, backup age, admins |

Settings are `WAH_*` environment variables or a `.env` file — see [`.env.example`](.env.example).

## Menu bar app

`wah-menubar` shows the server's status in the macOS menu bar of the server Mac (🟢 / 🟡 backup failed or over 2 h old / 🔴 server unreachable or DB check failing), with **Open admin UI** (`/admin`), **Back up now**, **Show logs**, **Restart server** and notifications when the status changes. It is an optional extra (`rumps`, `truststore`), macOS only.

On the server Mac, as the admin user (not `_wahdb`):

1. Create an API key on the admin pages (`/admin/api-keys`): kind `menubar`, scopes `admin:read` + `admin:backup`.
2. `deploy.sh` installs releases with the extra already (`uv sync --extra menubar` for a dev checkout), so just run:
   ```bash
   /opt/wah/current/.venv/bin/wah-menubar install
   ```
   It asks for the key, stores it in the login Keychain (service `wah-menubar`), writes `~/Library/LaunchAgents/com.wildatheart.wah-menubar.plist` and loads it. The app then starts at every login.

It talks to `https://wah-db.local` (override with `WAH_MENUBAR_URL`, e.g. `http://127.0.0.1:8000` in development; set it before `install` to bake it into the LaunchAgent) and trusts Caddy's CA through the macOS trust store. Run `wah-menubar` with no arguments to start it by hand. Its own log: `~/Library/Logs/wah-menubar.log`.

## Deploy

Releases are git tags `vX.Y.Z` matching the `pyproject.toml` version `X.Y.Z`. Pushing a tag runs `.github/workflows/deploy.yml`: build + GitHub Release, then (after approval in the `production` environment) `deploy/deploy.sh install` on the server Mac. Everything the server Mac needs is in `deploy/` (launchd plists, Caddyfile, pinned tools, sudoers, newsyslog). Design: `../dev-docs/07` and `09`; maintainers use `/deploy-server`.

## Layout

```
src/wah_server/
  api/        HTTP routers (validate, authorize, call one service)
  admin_ui/   server-rendered admin pages at /admin (cookie session + CSRF, Jinja2, no JS)
  auth/       passwords, tokens, permission table, who-is-calling
  services/   all business logic and writes, one transaction each, audited
  models/     SQLAlchemy tables (17, built around assets + asset_files)      schemas/  request/response models
  db/         engine, PRAGMAs, migrations helpers, server lock
  backup/     snapshot, retention, restore
  cli/        wah-server commands
  menubar/    wah-menubar status app (rumps UI in app.py only)
migrations/   Alembic
workers/resolve/  headless Resolve worker, its own uv project (see workers/resolve/README.md)
```
