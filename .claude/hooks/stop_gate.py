"""Stop hook: block the agent from finishing while repo-wide checks fail.

Runs only when the working tree has changes. Blocks once per stop attempt
(``stop_hook_active``) to avoid an endless loop; the git hooks and CI catch the rest.
"""

from __future__ import annotations

import sys

from _common import Result, read_event, report, run, tool


def working_tree_changed() -> bool:
    status = run("git status", ["git", "status", "--porcelain"])
    return status.failed or bool(status.output)


def main() -> int:
    event = read_event()
    if event.get("stop_hook_active") or not working_tree_changed():
        return 0

    results: list[Result] = [
        run("ruff format", [tool("ruff"), "format", "--check", "."]),
        run("ruff check", [tool("ruff"), "check", "."]),
        run("mypy", [tool("mypy")]),
        run("uv lock --check", ["uv", "lock", "--check"]),
        run("deptry", [tool("deptry"), "."]),
        run("pytest", [tool("pytest"), "-q"]),
    ]
    failures = [result for result in results if result.failed]
    return report(
        failures,
        "Repo-wide quality checks failed. Fix them before finishing "
        "(see doc/adr/0003-static-analysis-and-quality-gates.md):",
    )


if __name__ == "__main__":
    sys.exit(main())
