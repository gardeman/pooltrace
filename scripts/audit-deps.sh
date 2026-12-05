#!/usr/bin/env sh
# Audit every locked dependency (all groups) for known vulnerabilities.
# See doc/adr/0003-static-analysis-and-quality-gates.md
set -eu

requirements=$(mktemp)
trap 'rm -f "$requirements"' EXIT

# panda3d's Linux build comes from panda3d's own archive (ADR-0009), which pip-audit's
# PyPI-based database cannot audit, so it is left out of the audited set.
uv export --frozen --all-groups --no-emit-project --no-emit-package panda3d \
    --format requirements.txt --output-file "$requirements" >/dev/null
uv run --frozen pip-audit --strict --progress-spinner off \
    --disable-pip --require-hashes --requirement "$requirements"
