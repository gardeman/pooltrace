"""PostToolUse hook: auto-fix and check the file the agent just edited.

Formats and lint-fixes Python files, then reports remaining ruff findings, secrets and
GitHub Actions workflow problems back to the agent.
"""

from __future__ import annotations

import sys
from pathlib import Path

from _common import (
    PROJECT_DIR,
    SECRETS_BASELINE,
    SECRETS_EXCLUDED,
    Result,
    read_event,
    report,
    run,
    tool,
)


def edited_file(event: dict[str, object]) -> Path | None:
    """The edited file, if it is inside the project and still exists."""
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    raw = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(raw, str):
        return None
    path = Path(raw).resolve()
    if not path.is_file() or not path.is_relative_to(PROJECT_DIR):
        return None
    return path


def check_python(path: Path) -> list[Result]:
    target = str(path)
    run("ruff format", [tool("ruff"), "format", "--quiet", target])
    run("ruff fix", [tool("ruff"), "check", "--fix", "--quiet", target])
    return [run("ruff check", [tool("ruff"), "check", "--quiet", target])]


def check_workflow(path: Path) -> list[Result]:
    target = str(path)
    return [
        run("actionlint", [tool("actionlint"), target]),
        run("zizmor", [tool("zizmor"), "--quiet", target]),
    ]


def check_secrets(path: Path) -> list[Result]:
    if path.name in SECRETS_EXCLUDED or not SECRETS_BASELINE.exists():
        return []
    return [
        run(
            "detect-secrets",
            [tool("detect-secrets-hook"), "--baseline", str(SECRETS_BASELINE), str(path)],
        )
    ]


def main() -> int:
    path = edited_file(read_event())
    if path is None:
        return 0

    results: list[Result] = []
    relative = path.relative_to(PROJECT_DIR)
    if path.suffix in {".py", ".pyi"}:
        results += check_python(path)
    if relative.parts[:2] == (".github", "workflows") and path.suffix in {".yml", ".yaml"}:
        results += check_workflow(path)
    results += check_secrets(path)

    failures = [result for result in results if result.failed]
    return report(failures, f"Quality checks failed for {relative}. Fix these now:")


if __name__ == "__main__":
    sys.exit(main())
