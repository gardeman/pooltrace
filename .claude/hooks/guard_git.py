"""PreToolUse hook for Bash: refuse git commands that bypass the git hooks."""

from __future__ import annotations

import re
import sys

from _common import BLOCK, read_event

GIT_COMMIT_OR_PUSH = re.compile(r"\bgit\b[^;&|\n]*\b(commit|push)\b")
BYPASSES = (
    (re.compile(r"--no-verify\b"), "--no-verify"),
    (re.compile(r"\bgit\b[^;&|\n]*\bcommit\b[^;&|\n]*\s-[a-zA-Z]*n"), "git commit -n"),
    (re.compile(r"\bSKIP="), "SKIP="),
    (re.compile(r"core\.hooksPath"), "core.hooksPath"),
)


def main() -> int:
    tool_input = read_event().get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or not GIT_COMMIT_OR_PUSH.search(command):
        return 0
    for pattern, label in BYPASSES:
        if pattern.search(command):
            sys.stderr.write(
                f"Blocked: `{label}` bypasses the git quality hooks "
                "(doc/adr/0003-static-analysis-and-quality-gates.md). "
                "Fix the reported problems instead.\n"
            )
            return BLOCK
    return 0


if __name__ == "__main__":
    sys.exit(main())
