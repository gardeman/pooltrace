"""Shared helpers for the Claude Code quality hooks.

See doc/adr/0003-static-analysis-and-quality-gates.md. The hooks run through
``uv run --frozen python``, so the locked tools sit next to ``sys.executable``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECT_DIR = Path(os.environ.get("CLAUDE_PROJECT_DIR", Path.cwd())).resolve()
TOOLS_DIR = Path(sys.executable).parent
SECRETS_BASELINE = PROJECT_DIR / ".secrets.baseline"
SECRETS_EXCLUDED = {"uv.lock", ".secrets.baseline"}

# Exit code 2 makes Claude Code feed stderr back to the agent (and blocks a Stop).
BLOCK = 2


@dataclass(frozen=True)
class Result:
    """Outcome of one check."""

    name: str
    returncode: int
    output: str

    @property
    def failed(self) -> bool:
        return self.returncode != 0


def read_event() -> dict[str, Any]:
    """Parse the hook event JSON from stdin."""
    data: dict[str, Any] = json.load(sys.stdin)
    return data


def tool(name: str) -> str:
    """Path of a tool installed in the project environment, or its bare name."""
    candidate = TOOLS_DIR / name
    return str(candidate) if candidate.exists() else name


def run(name: str, args: list[str]) -> Result:
    """Run a check from the project directory and capture its output."""
    completed = subprocess.run(
        args,
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    output = (completed.stdout + completed.stderr).strip()
    return Result(name=name, returncode=completed.returncode, output=output)


def report(failures: list[Result], header: str) -> int:
    """Write failed checks to stderr and return the hook exit code."""
    if not failures:
        return 0
    lines = [header]
    lines.extend(
        f"\n## {failure.name} (exit {failure.returncode})\n{failure.output}" for failure in failures
    )
    sys.stderr.write("\n".join(lines) + "\n")
    return BLOCK
