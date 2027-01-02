# wah-server

Central API + SQLite database for the Wild at Heart pipeline (Relay and the Resolve plugin). `/api/v2` is the asset system; `/api/v1` runs the server itself: sign-in, people, Macs, locations, software, backups and live events. Design docs: `../dev-docs/` — read the relevant one before changing behaviour (data model: `02`, write rules: `03`, API: `04`, security: `05`).

## Code size — hard limits

| Limit | Value | Enforced by |
|---|---|---|
| Lines per file (`src/`, `scripts/`) | **300** | `scripts/check_size.py` (hook + CI) |
| Lines per test file | **500** | `scripts/check_size.py` |
| Lines per function | **40** | `scripts/check_size.py` |
| Cyclomatic complexity per function | **8** | ruff `C901` |
| Arguments per function | **5** | ruff `PLR0913` |
| Branches / returns per function | **10 / 5** | ruff `PLR0912` / `PLR0911` |
| Nesting depth | **3** | ruff `PLR1702` |
| Line length | **100** | ruff format |

After every edit, a hook runs `check_size.py` on the file. If it reports a violation, **fix it before doing anything else** — split the function or module; don't raise the limit. Run everything with `python3 scripts/check_size.py` (whole repo) and `uv run ruff check`.

Exemptions are rare and need a reason a reviewer would accept: `# size: allow <reason>` on the line above the `def` (or in a file's first 5 lines). Never add one just to get past the hook.

## Keep it simple

- Write the most direct code that solves the problem in front of you. No speculative options, plugin systems, base classes or config for things nobody asked for.
- One function does one thing; its name says what. If you need "and" in the name, split it.
- Prefer plain functions and dataclasses/Pydantic models over class hierarchies. Inherit only from framework types (SQLAlchemy `Base`, Pydantic `BaseModel`).
- Return early instead of nesting. Handle the error case first, then the main path flat.
- No clever one-liners, metaprogramming, or magic. Code is read far more than written.
- Don't duplicate logic that already exists — search `src/wah_server/services/` first. But don't extract a shared helper until the third copy.
- Delete dead code; don't comment it out. Git remembers.
- Comments explain *why*, not *what*. Every public function in `services/` has a one-line docstring.
- Type-annotate everything; `pyright` must pass.

## Structure rules (from `../dev-docs/01-architecture.md`)

- **Routers don't write.** `api/*` validates, checks auth, calls one service function. Nothing else.
- **One service call = one transaction**, with its audit row inside it (`../dev-docs/03-write-logic.md`).
- Everything stored is an asset: one row in `assets`, its files in `asset_files` (one row per file per place). Don't add a parallel table for a new kind of file.
- The server never knows what a type means. Types, fields, paths and roles come from the studio's `schema.yml` (`services/catalog/`).
- Prefer a column over a new table.
- One module per responsibility; a module over ~250 lines is a sign it has two.

For the full rulebook and the refactoring playbook, use the `clean-code` skill (`/clean-code` reviews your current changes).

## Git workflow

`main` is protected (PR + green CI, linear history). Design: `../dev-docs/09-ci-cd.md`.

- **Never commit on `main`.** Start each task from fresh `origin/main` on a branch: `git fetch origin && git switch -c <type>/<short-name> origin/main` (`feat/`, `fix/`, `chore/`, `docs/`, `refactor/`). If another task already has a branch or worktree, don't touch it.
- Commit at each working step. Conventional Commit subject (`feat: add roll import`), body says why. Never commit secrets, `.env`, databases or build output.
- Before pushing, run what CI runs: `uv lock --check && uv run ruff check . && uv run ruff format --check . && python3 scripts/check_size.py && uv run pyright && uv run pytest`.
- When the task is done: `git push -u origin HEAD`, then `gh pr create` with a summary and how it was tested, and report the PR link. The user merges it: never run `gh pr merge`. Tests run in parallel (`-n auto` in pyproject); use `-n0` for a debugger. PRs test on Ubuntu only; macOS runs on `main`.
- If CI fails on your PR, fix it on the same branch with a new commit. Never force-push a branch someone else has reviewed.
- **Never** create, move or delete tags, create GitHub Releases, or push to `main`. Releasing happens only through `/deploy-server`, started by the user.
