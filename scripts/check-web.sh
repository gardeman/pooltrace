#!/usr/bin/env bash
# Web app checks (ADR-0013): generated API types in sync, Biome, svelte-check, Vitest,
# the build, Playwright end to end against pooltrace serve, and pnpm audit.
# Runs before push and in CI.
set -euo pipefail
cd "$(dirname "$0")/../web"
pnpm install --frozen-lockfile --prefer-offline --silent
pnpm --silent types:check
pnpm --silent lint
pnpm --silent check
pnpm --silent test
pnpm --silent build
pnpm exec playwright install chromium >/dev/null
pnpm --silent e2e
pnpm audit --prod=false
echo "web: types in sync, lint, types, unit and end-to-end tests, build and audit pass"
