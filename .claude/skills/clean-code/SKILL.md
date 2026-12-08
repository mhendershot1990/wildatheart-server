---
name: clean-code
description: Code-quality rules for wah-server — size limits, simplicity rules, and how to refactor code that breaks them. Use when writing or refactoring Python in this repo, when the size-check hook reports a violation, or when the user asks to review or clean up code (/clean-code reviews the current diff).
argument-hint: "[path | --all]"
---

# Clean code for wah-server

The goal is code a new person can read top to bottom and understand on the first pass. Small files, short functions, plain Python, no cleverness. Limits are summarized in `CLAUDE.md`; this skill is the detail and the playbook.

## When invoked as `/clean-code`

Review, then fix with the user's agreement:

1. **Scope**: argument path → that path; `--all` → `src tests scripts`; nothing → changed files: `git diff --name-only HEAD -- '*.py'` plus untracked `git ls-files --others --exclude-standard -- '*.py'`.
2. **Run the checks** and keep the output:
   ```bash
   python3 scripts/check_size.py <files>
   uv run ruff check <files>
   uv run ruff format --check <files>
   uv run pyright <files>
   ```
   If `pyproject.toml` doesn't exist yet (before scaffolding), run only `check_size.py`.
3. **Read each file** and check it against the review checklist below. Tool output catches size; you catch design.
4. **Report** findings grouped by file, most important first: rule broken → line → the concrete fix. Don't pad with praise or nitpicks the formatter will fix anyway.
5. **Ask** before applying refactors larger than a rename or an extract-function. Run the tests (`uv run pytest`) after every refactor; a refactor that changes behaviour is a bug.

## Limits

| What | Limit | Notes |
|---|---|---|
| File (src, scripts) | 300 lines | Aim for < 200. |
| Test file | 500 lines | One test module per source module. |
| Function | 40 lines | Aim for < 20. Counted from `def` to its last line, docstring included. |
| Complexity (C901) | 8 | |
| Arguments | 5 | More → pass a Pydantic model or dataclass. |
| Branches / returns | 10 / 5 | |
| Nesting | 3 levels | |
| Line | 100 chars | ruff format handles it. |

Exempt only with `# size: allow <reason>` (line above the `def`, or first 5 lines of the file). Acceptable reasons: generated code, a lookup table, a migration-like list of steps that reads better linearly. **Not** acceptable: "it's complicated", "will refactor later", "tests are long".

## Refactoring playbook — when a limit is hit

Pick the first that fits:

**Function too long / too complex**
1. **Split by phase.** Most long functions are "validate → load → compute → write → respond". Make each phase a named function; the original becomes a 5–10 line outline.
2. **Guard clauses.** Replace `if ok: <30 lines> else: raise` with `if not ok: raise` and dedent.
3. **Lookup table instead of if/elif chains.** Status transitions, event-type dispatch and format detection are dicts, not ladders.
4. **Extract the loop body.** `for f in files: <20 lines>` → `for f in files: reconcile_file(f, ...)`.
5. **Too many arguments** → they usually travel together; make a dataclass/Pydantic model.

**File too long**
1. **Split by responsibility**, not alphabetically: `offloads.py` → `offloads/register.py`, `offloads/reconcile.py`, `offloads/status.py`, with `offloads/__init__.py` re-exporting the public functions so callers don't change.
2. **One format/event per module** where there's a family: `clip_grouping/red.py`, `clip_grouping/sony_xavc.py`, …
3. Move pure helpers that aren't specific to the module into a small, named module (`paths.py`, `timecode.py`) — not into `utils.py`.

Never "fix" a size violation by cramming lines together, removing blank lines, or moving code into a lambda.

## Review checklist

**Simplicity**
- [ ] Could this be done with less code or fewer concepts? Remove options, layers or abstractions nobody uses yet.
- [ ] No base classes, factories, registries or plugin systems unless there are ≥ 3 real implementations today.
- [ ] No premature generality: a helper is extracted on the third copy, not the first.
- [ ] No dead code, commented-out code, or `TODO` without an issue reference.

**Readability**
- [ ] Names say what things are (`expected_bytes`, not `eb`; `reconcile_destination`, not `process`).
- [ ] Each function does one thing; no `and` in names.
- [ ] Flat control flow: early returns, ≤ 3 levels of nesting.
- [ ] Comments explain *why*; no comments restating the code.
- [ ] Public service functions have a one-line docstring.

**Project rules** (`../dev-docs/`)
- [ ] Routers only validate, authorize and call one service function.
- [ ] Every write is inside a service function's single transaction, with its audit row.
- [ ] Status changes go through the transition table; derived statuses via `recompute_*`.
- [ ] No string-built SQL; paths normalized and checked against the project root.
- [ ] No secrets, tokens or full request bodies in logs.

**Tests**
- [ ] New behaviour has a test; bug fixes have a test that fails without the fix.
- [ ] Tests read as examples: arrange / act / assert, no logic in tests, fixtures from `tests/fixtures/`.

## ruff configuration (for `pyproject.toml` at scaffold time)

```toml
[tool.ruff]
line-length = 100
target-version = "py314"

[tool.ruff.lint]
select = ["E", "F", "W", "I", "B", "UP", "SIM", "C90", "PL", "RUF", "N", "S", "PTH", "RET", "ARG"]
ignore = ["PLR2004"]  # magic numbers: too noisy for status codes and limits
preview = true        # needed for PLR1702 (nesting depth)
explicit-preview-rules = true
extend-select = ["PLR1702"]

[tool.ruff.lint.mccabe]
max-complexity = 8

[tool.ruff.lint.pylint]
max-args = 5
max-branches = 10
max-returns = 5
max-statements = 30
max-nested-blocks = 3

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "PLR0913", "ARG"]
"migrations/**" = ["ALL"]

[tool.wah.size]
max_file_lines = 300
max_test_file_lines = 500
max_function_lines = 40
exclude = ["migrations/", ".venv/", "build/"]
```

Changing any limit is a team decision made in a PR that touches only the limit, not alongside the code that needed it.
