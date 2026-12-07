# AGENTS.md

Guidance for AI coding agents working in this repository. This is the single source
of truth for agent instructions; harness-specific files (e.g. `CLAUDE.md`) only point
here.

## Project

pooltrace: live shot prediction for pool from a fixed, angled ceiling webcam.

- **Status:** prototype; milestones M0 (capture and calibrate), M1 (balls), M2
  (physics and overlay with manual aim), M3 (cue detection), M4 (robustness), M5
  (physical model), M6 (table profiles), M7 (server mode) and M8 (web UI) are
  implemented in `src/pooltrace/` and `web/`.
  Document new commands here.
- **Python 3.13:** pooltool (the physics engine) supports Python up to 3.13 and, on
  Linux, a panda3d build from panda3d's own archive, configured as a uv index in
  `pyproject.toml` ([ADR-0009](doc/adr/0009-m5-physical-model-design.md)). Do not move
  to 3.14 until pooltool supports it.
- **Code layout:** a pure, tested core (`table`, `intrinsics`, `outline`, `pose`,
  `ballsize`, `manual`, `calibration`, `warp`) behind a thin OpenCV GUI shell
  (`cli`), with capture (`capture`, which also reads video files) and live-view
  rendering (`live`) kept testable, see [ADR-0004](doc/adr/0004-m0-capture-and-calibration-design.md).
  Balls are detected in `balls` and tracked in `tracking`, see
  [ADR-0005](doc/adr/0005-m1-ball-detection-and-tracking-design.md); the synthetic
  renderer draws styled balls with shadows and, with `cushions=True`, cloth cushions.
  Shots are predicted in `physics` (a `ShotPrediction` value in table millimetres),
  aimed with the mouse in `aim` and drawn in `overlay`, see
  [ADR-0006](doc/adr/0006-m2-shot-prediction-and-manual-aim-design.md). The cue is
  found and turned into an aim in `cue`, and `shot` follows the phases of play and
  picks the aim source, see [ADR-0007](doc/adr/0007-m3-cue-detection-and-aim-design.md);
  the synthetic renderer draws a cue with `cue=CueStick(...)`. Live detection is
  incremental (`BallDetector.follow_view`), fast balls are followed with motion
  streaks (`motion`), and `replay` scores recorded clips against shot labels, see
  [ADR-0008](doc/adr/0008-m4-robustness-measurement-and-speed-design.md). Measure
  pipeline changes with `uv run pooltrace replay clips/m1/*.mp4 --labels
  tests/data/m1-shots.json` (the clips are local, not in git). Shots are simulated with
  pooltool in `simulation` (`Simulator`, `PhysicalPredictor`) behind the same
  `ShotPrediction` value; `physics` keeps the geometric model, used for the aim
  confidence and by `--model geometric`. The table it simulates is a `TableProfile`
  (`profile`, a TOML file; the default ships as `src/pooltrace/profiles/default.toml`),
  and `measure` fits the rolling resistance and cushion restitution from tracked clips
  for `pooltrace measure-table`, see
  [ADR-0010](doc/adr/0010-m6-table-profiles-design.md).
  `pooltrace serve` is a second shell beside the OpenCV one: `engine` runs the pipeline
  in its own thread and publishes `state.Snapshot`s, `server` is the FastAPI app (REST,
  WebSocket, MJPEG, token guard, test page in `static/`), `setup` holds the
  step-by-step calibration and `jobs` runs `replay` and `measure-table` with progress
  (the commands use the same functions), see
  [ADR-0011](doc/adr/0011-m7-server-mode-design.md). Test the server headless with
  FastAPI's test client on synthetic clips (`tests/test_server.py`).
  The web app in `web/` (Svelte 5 + Vite + TypeScript, pnpm) uses only that API, see
  [ADR-0013](doc/adr/0013-m8-web-ui-design.md) and `doc/web-app.md`. Its API types
  (`web/src/lib/api-types.ts`) are generated from `doc/reference/openapi.json`: after
  changing a route, run `uv run python scripts/gen_reference.py` and `pnpm types` in
  `web/`. Logic goes in `web/src/lib/` with Vitest tests next to it; screens in
  `web/src/routes/`. `scripts/check-web.sh` (pre-push and CI) runs Biome, svelte-check,
  Vitest, the build, Playwright end to end against `pooltrace serve` on a synthetic table
  (`web/e2e/`), and `pnpm audit`.
  Keep GUI code in the shell and test new algorithms on synthetic renders
  (`tests/synthetic.py`), since agents and CI have no camera or display. Real frames
  from the table live in `tests/data/` (`tests/test_real_frames.py`); they catch what
  renders miss, such as cloth-covered cushions and lamp glare, so add new ones there
  (stills from `pooltrace record` are raw, lossless frames).
- **Documentation site:** MkDocs Material from `doc/` (`mkdocs.yml`, hooks in
  `scripts/mkdocs_hooks.py`), published from `main` to
  <https://gardeman.github.io/pooltrace/> by `.github/workflows/docs.yml`, see
  [ADR-0012](doc/adr/0012-documentation-site-and-community-standards.md).
  `doc/reference/` is generated: after changing a command, option or route, run
  `uv run python scripts/gen_reference.py` in the same commit; `scripts/check-docs.sh`
  (pre-push and CI) fails when it is stale or the site has a broken link. Contributor
  guidance for humans is in `CONTRIBUTING.md`; keep it in step with this file.
- **What and why:** [`README.md`](README.md) holds the scope, requirements, targets
  and milestones. Read it before proposing designs.
- **Decisions:** [`doc/adr/`](doc/adr/). Check the existing ADRs before suggesting
  something they already settle or rejected.

## Architecture decisions (ADRs)

ADRs use [MADR 4.0.0](https://adr.github.io/madr/) and are managed with the
[`adrs`](https://github.com/joshrotenberg/adrs) CLI (configured in `adrs.toml`).
Always use the CLI for ADR operations instead of creating, renaming or relinking ADR
files by hand. Only the body text is edited manually.

| Task                     | Command                                          |
| ------------------------ | ------------------------------------------------ |
| Create an ADR            | `adrs new --no-edit "Title"` (then fill in body) |
| Create an accepted ADR   | `adrs new --no-edit --status accepted "Title"`   |
| Supersede ADR N          | `adrs new --no-edit --supersedes N "Title"`      |
| Link ADRs                | `adrs link 3 Amends 2`                           |
| Change status            | `adrs status N accepted`                         |
| List                     | `adrs list -l`                                   |
| Check repository health  | `adrs doctor` (run after every ADR change)       |

Without `--no-edit`, `adrs new` opens an interactive editor.

Rules (from [ADR-0001](doc/adr/0001-record-architecture-decisions.md)):

- Architecturally significant changes come with an ADR.
- Accepted ADRs on `main` are immutable. A changed decision gets a new ADR that
  supersedes or amends the old one.
- Follow the MADR template: in Pros and Cons, list every option from "Considered
  Options", with headings that match the option titles exactly. Write "Chosen option"
  as `"<title>", because <justification>`.
- Link to other ADRs with relative Markdown links, not bare "ADR-000N" text.

## Quality checks

Static analysis runs in three layers, described in
[ADR-0003](doc/adr/0003-static-analysis-and-quality-gates.md). All tools are `uv` dev
dependencies, locked in `uv.lock`.

| Task                                  | Command                                                      |
| ------------------------------------- | ------------------------------------------------------------ |
| Set up the environment and git hooks  | `uv sync && uv run pre-commit install`                       |
| Run every check (same as CI)          | `uv run pre-commit run --all-files --hook-stage manual`      |
| Format and lint                       | `uv run ruff format . && uv run ruff check --fix .`          |
| Type check                            | `uv run mypy`                                                |
| Run the tests                         | `uv run pytest`                                              |
| Run the app                           | `uv run pooltrace --help`                                    |
| Regenerate the CLI and API reference  | `uv run python scripts/gen_reference.py`                     |
| Preview the docs site                 | `uv run mkdocs serve`                                        |
| Build the web app                     | `cd web && pnpm install && pnpm build`                       |
| Run the web app's checks              | `scripts/check-web.sh`                                       |
| Regenerate the web app's API types    | `cd web && pnpm types`                                       |
| Serve the API on a clip               | `uv run pooltrace serve --video clips/m1/shot3.mp4 --loop`   |
| Add a dev tool                        | `uv add --dev <package>`                                     |
| Accept a false-positive secret        | `uv run detect-secrets scan --baseline .secrets.baseline`    |

- Claude Code hooks (`.claude/settings.json`) check each edited file and run the
  repo-wide checks before you finish. When a hook reports findings, fix them; do not
  work around the hook.
- Never bypass the git hooks (`--no-verify`, `SKIP=`, `core.hooksPath`); the Bash hook
  refuses these.
- Fix lint and type errors rather than silencing them. When a suppression is
  unavoidable, use a specific code (`# noqa: S603`, `# type: ignore[attr-defined]`)
  with a short reason.
- New checks go into `.pre-commit-config.yaml`, so they run in both git hooks and CI.
- Only releases at least 7 days old are locked or installed: `exclude-newer` in
  `pyproject.toml` (uv), `minimumReleaseAge` in `web/pnpm-workspace.yaml` (pnpm) and the
  Dependabot cooldown share that window. A version floor (`>=`, `^`) is a compatibility
  requirement, never the newest release you happened to install: the lock file picks the
  newest release inside the window. If a floor is newer than the window allows, lower the
  floor. `panda3d` is the one exception (own index without upload dates, pinned exactly).

## Domain conventions

- Internal state (ball positions, aim, predicted paths) uses top-down table
  coordinates in millimetres. Convert to camera pixels only for rendering.
- Pool balls are 57.15 mm in diameter; ball centres sit 28.6 mm above the cloth.

## Writing and git

- Write documentation in English with British spelling (centre, colour, vectorised),
  matching the existing docs.
- Never commit directly to `main`; work on a branch and merge through a PR.
- Use imperative commit subjects ("Add …", "Fix …").
