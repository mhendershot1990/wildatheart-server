# wah-server

Central API and SQLite database for the Wild at Heart media pipeline. Design: [`../dev-docs/`](../dev-docs/README.md). Code rules: [`CLAUDE.md`](CLAUDE.md).

## Develop

Requires [uv](https://docs.astral.sh/uv/) (the pinned version in `pyproject.toml`); uv installs the pinned Python.

```bash
uv sync                                   # install exactly what uv.lock says
uv run wah-server migrate                 # create/upgrade var/wah.db
uv run wah-server create-admin --username you
uv run wah-server serve                   # http://127.0.0.1:8000/api/v1/docs
```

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
| `wah-server selfcheck` | Database, schema, permissions, backup age, admins |

Settings are `WAH_*` environment variables or a `.env` file — see [`.env.example`](.env.example).

## Deploy

Releases are git tags `vX.Y.Z` matching the `pyproject.toml` version `X.Y.Z`. Pushing a tag runs `.github/workflows/deploy.yml`: build + GitHub Release, then (after approval in the `production` environment) `deploy/deploy.sh install` on the server Mac. Everything the server Mac needs is in `deploy/` (launchd plists, Caddyfile, pinned tools, sudoers, newsyslog). Design: `../dev-docs/07` and `09`; maintainers use `/deploy-server`.

## Layout

```
src/wah_server/
  api/        HTTP routers (validate, authorize, call one service)
  auth/       passwords, tokens, permission table, who-is-calling
  services/   all business logic and writes, one transaction each, audited
  models/     SQLAlchemy tables      schemas/  request/response models
  db/         engine, PRAGMAs, migrations helpers, server lock
  backup/     snapshot, retention, restore
  cli/        wah-server commands
migrations/   Alembic
```
