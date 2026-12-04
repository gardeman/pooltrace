---
number: 3
title: Static analysis and quality gates
status: proposed
date: 2026-12-04
---

# Static analysis and quality gates

## Context and Problem Statement

pooltrace is about to get its first Python code (see
[the initial prototype architecture](0002-initial-prototype-architecture.md)). Most of
the code will be written by AI agents working in parallel worktrees under an
orchestrator, in a "software factory" set-up where no human waits for each step.
Badly formatted, untyped or insecure code, leaked secrets and vulnerable dependencies
must be caught before they reach `main`, and ideally before an agent even reports its
work as done.

Which checks do we run, with which tools, and at which point in the workflow?

## Decision Drivers

* **Catch problems as early as possible.** The cheapest place to fix a problem is the
  agent session that introduced it, while the context is still loaded.
* **One source of tool versions.** Every layer must run the same tool versions, so a
  check that passes locally also passes in CI.
* **Python tooling through `uv`.** Tools are installed as `uv` dev dependencies and
  pinned in `uv.lock`, not installed globally or fetched separately by each runner.
* **Latency is acceptable, gaps are not.** Agents run unattended, so a hook that takes
  tens of seconds is fine. A check that can be skipped is not.
* **Cost is distributed by frequency.** Cheap per-file checks run on every edit; slow
  or networked checks run less often; CI runs everything.
* **CI is the final authority.** Local hooks can be bypassed or missing on a fresh
  machine; GitHub Actions cannot.

## Considered Options

* Layered gates: Claude Code hooks, then git hooks, then GitHub Actions, all running
  `uv`-locked tools
* Git hooks and GitHub Actions only
* GitHub Actions only

## Decision Outcome

Chosen option: "Layered gates: Claude Code hooks, then git hooks, then GitHub Actions,
all running `uv`-locked tools", because it gives agents feedback inside the session
that caused a problem, while CI still guarantees that every check has run before
merge.

### Tools

All tools are in the `dev` dependency group in `pyproject.toml` and locked in
`uv.lock`, except gitleaks, which is not a Python package and runs only in CI.

| Concern                                   | Tool                          |
| ----------------------------------------- | ----------------------------- |
| Formatting                                | `ruff format`                 |
| Linting, import order, security lints     | `ruff check` (incl. `S` rules from Bandit) |
| Type checking                             | `mypy --strict`               |
| Secrets in changed files                  | `detect-secrets` with a committed baseline |
| Secrets in the full git history           | gitleaks (CI only)            |
| Missing, unused or transitive dependencies | `deptry`                     |
| Known-vulnerable dependencies             | `pip-audit` on the locked set |
| Lockfile in sync with `pyproject.toml`    | `uv lock --check`             |
| GitHub Actions workflow errors            | `actionlint` (`actionlint-py`) |
| GitHub Actions workflow security          | `zizmor`                      |
| File hygiene (YAML/TOML syntax, merge markers, large files, private keys, whitespace) | `pre-commit-hooks` |
| Git hook runner                           | `pre-commit`                  |

Configuration lives in `pyproject.toml` (ruff, mypy, deptry) and
`.pre-commit-config.yaml`. Every pre-commit hook is a `local` hook that calls
`uv run --frozen`, so pre-commit never downloads its own copies of the tools.

### Where each check runs

| Check               | Claude: after each edit | Claude: before stopping | git pre-commit | git pre-push | GitHub Actions |
| ------------------- | :---------------------: | :---------------------: | :------------: | :----------: | :------------: |
| ruff format + check | edited file             | whole repo              | staged files   |              | all files      |
| mypy                |                         | whole repo              | whole repo     |              | whole repo     |
| detect-secrets      | edited file             |                         | staged files   |              | all files      |
| actionlint + zizmor | edited workflow         |                         | staged workflows |            | all workflows  |
| file hygiene        |                         |                         | staged files   |              | all files      |
| uv lock --check     |                         | yes                     | when `pyproject.toml`/`uv.lock` change | | yes  |
| deptry              |                         | yes                     |                | yes          | yes            |
| pip-audit           |                         |                         |                | yes          | yes, and weekly |
| gitleaks (history)  |                         |                         |                |              | yes            |

* **Claude Code hooks** (`.claude/settings.json`, scripts in `.claude/hooks/`):
  * `PostToolUse` on file edits auto-fixes formatting and lint, then reports any
    remaining ruff, secret or workflow findings back to the agent so it fixes them
    straight away.
  * `Stop` runs the repo-wide checks whenever the working tree has changes and blocks
    the agent from finishing until they pass. To avoid an endless loop, it blocks once
    per stop attempt; anything left is caught by the git hooks.
  * `PreToolUse` on Bash refuses `git commit`/`git push` with `--no-verify` and the
    `SKIP` variable, so agents cannot bypass the git hooks.
* **Git hooks** (`pre-commit`, installed for the `pre-commit` and `pre-push` stages)
  apply to humans and to agent harnesses without Claude Code hooks.
* **GitHub Actions** (`.github/workflows/ci.yml`) runs every pre-commit and pre-push
  hook on all files, plus a gitleaks scan of the full history, on pull requests,
  pushes to `main`, a weekly schedule (to pick up newly published vulnerabilities)
  and on demand. Actions are pinned to commit SHAs, and Dependabot keeps them and the
  `uv` dependencies up to date.

### Consequences

* Good, because agents fix most problems in the same session, before any commit.
* Good, because `uv.lock` pins every tool version, so local and CI results agree.
* Good, because CI runs everything, so a missing or bypassed local hook cannot let a
  problem reach `main` once branch protection requires the CI checks.
* Good, because `mypy --strict` and ruff's `S` rules apply from the first line of code,
  when adopting them costs nothing.
* Bad, because agent sessions and commits get slower (seconds to tens of seconds per
  hook), which we accept since no human is waiting.
* Bad, because the Claude hooks need `uv` on the machine; without it they fail open and
  only the git hooks and CI apply.
* Neutral, because secrets are scanned by two tools: `detect-secrets` locally (a Python
  package) and gitleaks in CI (stronger rules, full history).
* Neutral, because test clips and other large binaries are blocked by the large-file
  check (1 MB); they need a separate storage decision.

### Confirmation

* CI fails on any finding, and branch protection on `main` requires the CI job to
  pass.
* `uv run pre-commit run --all-files --hook-stage pre-push` reproduces the CI checks
  locally.
* New checks are added to `.pre-commit-config.yaml` first, so they automatically run
  in both git hooks and CI.

## Pros and Cons of the Options

### Layered gates: Claude Code hooks, then git hooks, then GitHub Actions, all running `uv`-locked tools

* Good, because feedback reaches the agent at the moment it makes the mistake.
* Good, because each layer is a safety net for the one before it.
* Bad, because there are three places to configure, which can drift apart.
  Mitigated by running all git hooks and CI through one `.pre-commit-config.yaml`.

### Git hooks and GitHub Actions only

* Good, because it is the common, well-understood set-up.
* Bad, because agents only find out at commit time, after they consider the work
  done, which costs an extra round trip in an orchestrated workflow.

### GitHub Actions only

* Good, because there is a single place to configure.
* Bad, because problems surface only after a push, often after the agent session has
  ended, so the fix needs a new session that has to reload the context.
* Bad, because a secret pushed to a public repository is already exposed by the time
  CI catches it.

## More Information

* Recommended repository settings, outside this repository's files: enable GitHub
  secret scanning with push protection (free for public repositories), and protect
  `main` so that the `ci` checks must pass before merging.
* Tests (`pytest`) are not part of this decision. They get added to the same layers
  (`Stop`, pre-push, CI) together with the first code.
* [ruff](https://docs.astral.sh/ruff/), [mypy](https://mypy.readthedocs.io/),
  [detect-secrets](https://github.com/Yelp/detect-secrets),
  [gitleaks](https://github.com/gitleaks/gitleaks),
  [deptry](https://deptry.com/), [pip-audit](https://github.com/pypa/pip-audit),
  [zizmor](https://docs.zizmor.sh/), [actionlint](https://github.com/rhysd/actionlint),
  [pre-commit](https://pre-commit.com/),
  [Claude Code hooks](https://docs.claude.com/en/docs/claude-code/hooks)
