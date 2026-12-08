# wah-server

Central API + SQLite database for the Wild at Heart pipeline (launcher, OffShoot hooks, Resolve worker). Design docs: `../dev-docs/` — read the relevant one before changing behaviour (data model: `02`, write rules: `03`, API: `04`, security: `05`).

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

- **Routers don't write.** `api/v1/*` validates, checks auth, calls one service function. Nothing else.
- **One service call = one transaction**, with its audit row inside it (`../dev-docs/03-write-logic.md`).
- Status changes only via the transition tables; derived statuses only via `recompute_*`.
- One module per responsibility; a module over ~250 lines is a sign it has two.

For the full rulebook and the refactoring playbook, use the `clean-code` skill (`/clean-code` reviews your current changes).
