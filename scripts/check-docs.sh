#!/usr/bin/env bash
# Documentation checks (ADR-0012): the generated CLI and HTTP API references match the
# code, and the site builds without warnings. Runs before push and in CI.
set -euo pipefail
cd "$(dirname "$0")/.."
uv run --frozen python scripts/gen_reference.py --check
site="$(mktemp -d)"
trap 'rm -rf "$site"' EXIT
NO_MKDOCS_2_WARNING=1 uv run --frozen mkdocs build --strict --quiet --site-dir "$site"
echo "documentation: references in sync, site builds"
