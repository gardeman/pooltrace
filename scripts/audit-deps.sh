#!/usr/bin/env sh
# Audit every locked dependency (all groups) for known vulnerabilities.
# See doc/adr/0003-static-analysis-and-quality-gates.md
set -eu

requirements=$(mktemp)
trap 'rm -f "$requirements"' EXIT

uv export --frozen --all-groups --no-emit-project --format requirements.txt \
    --output-file "$requirements" >/dev/null
uv run --frozen pip-audit --strict --progress-spinner off \
    --disable-pip --require-hashes --requirement "$requirements"
