#!/usr/bin/env python3
"""Enforce file and function length limits for this repo.

Usage:
  check_size.py [PATH ...]   check .py files under the given paths (default: src tests scripts)
  check_size.py --hook       Claude Code PostToolUse hook: read the tool call JSON from stdin,
                             check the edited file, exit 2 with the violations on stderr

Limits live in pyproject.toml under [tool.wah.size] (defaults below).
To exempt a function or file, put a comment with a reason on the line above the `def`/`class`,
or in the first 5 lines of the file:   # size: allow <why this can't be split>
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = {
    "max_file_lines": 300,
    "max_test_file_lines": 500,
    "max_function_lines": 40,
    "exclude": ["migrations/", ".venv/", "build/"],
}
DEFAULT_PATHS = ["src", "tests", "scripts"]
ALLOW = re.compile(r"#\s*size:\s*allow\s+\S")


def load_limits() -> dict:
    limits = dict(DEFAULTS)
    try:
        import tomllib  # Python 3.11+
    except ImportError:
        return limits
    pyproject = ROOT / "pyproject.toml"
    if pyproject.exists():
        config = tomllib.loads(pyproject.read_text())
        limits.update(config.get("tool", {}).get("wah", {}).get("size", {}))
    return limits


def is_excluded(path: Path, limits: dict) -> bool:
    rel = path.resolve().as_posix()
    return any(f"/{part.strip('/')}/" in f"{rel}/" for part in limits["exclude"])


def is_test(path: Path) -> bool:
    return "tests" in path.parts or path.name.startswith("test_")


def file_allowed(lines: list[str]) -> bool:
    return any(ALLOW.search(line) for line in lines[:5])


def function_allowed(lines: list[str], node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    first = min([node.lineno] + [d.lineno for d in node.decorator_list])
    above = lines[first - 2] if first >= 2 else ""
    return bool(ALLOW.search(above))


def check_file(path: Path, limits: dict) -> list[str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if file_allowed(lines):
        return []
    problems = []
    max_file = limits["max_test_file_lines"] if is_test(path) else limits["max_file_lines"]
    if len(lines) > max_file:
        problems.append(
            f"{path}: file is {len(lines)} lines (max {max_file}). "
            "Split it into smaller modules by responsibility."
        )
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return problems  # ruff/pytest will report the syntax error
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        length = (node.end_lineno or node.lineno) - node.lineno + 1
        if length > limits["max_function_lines"] and not function_allowed(lines, node):
            problems.append(
                f"{path}:{node.lineno}: function `{node.name}` is {length} lines "
                f"(max {limits['max_function_lines']}). Extract well-named helpers."
            )
    return problems


def iter_py_files(paths: list[str]) -> list[Path]:
    files = []
    for name in paths:
        p = (ROOT / name) if not Path(name).is_absolute() else Path(name)
        if p.is_file() and p.suffix == ".py":
            files.append(p)
        elif p.is_dir():
            files.extend(sorted(p.rglob("*.py")))
    return files


def run_cli(paths: list[str]) -> int:
    limits = load_limits()
    problems = []
    for path in iter_py_files(paths or DEFAULT_PATHS):
        if not is_excluded(path, limits):
            problems.extend(check_file(path, limits))
    for problem in problems:
        print(problem)
    if problems:
        print(f"\n{len(problems)} size violation(s). See CLAUDE.md → Code size.")
    return 1 if problems else 0


def run_hook() -> int:
    payload = json.load(sys.stdin)
    tool_input = payload.get("tool_input", {})
    file_path = tool_input.get("file_path") or payload.get("tool_response", {}).get("filePath")
    if not file_path:
        return 0
    path = Path(file_path)
    limits = load_limits()
    if path.suffix != ".py" or not path.exists() or is_excluded(path, limits):
        return 0
    problems = check_file(path, limits)
    if not problems:
        return 0
    print("Size limits exceeded — refactor before continuing:", file=sys.stderr)
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)
    return 2  # exit 2 = shown to Claude as feedback on its edit


def main(argv: list[str]) -> int:
    if argv[:1] == ["--hook"]:
        return run_hook()
    return run_cli(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
