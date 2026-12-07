# Contributing to pooltrace

Thank you for helping. pooltrace predicts pool shots live from a ceiling webcam; the
[README](README.md) explains what it does and the
[documentation site](https://gardeman.github.io/pooltrace/) how to use it. By
contributing you agree that your work is published under the [MIT license](LICENSE)
and that you follow the [code of conduct](CODE_OF_CONDUCT.md).

## Set up

You need [uv](https://docs.astral.sh/uv/). It installs the Python version the project
pins (3.13) and every tool, locked in `uv.lock`:

```sh
uv sync
uv run pre-commit install    # git hooks: checks on commit, more on push
```

## Make a change

1. **Discuss larger changes first** in an issue, so the design can be agreed before
   you write it.
2. **Work on a branch** and open a pull request against `main`; nothing is committed to
   `main` directly.
3. **Record architecture decisions** as ADRs in [`doc/adr/`](doc/adr/) with the
   [`adrs`](https://github.com/joshrotenberg/adrs) CLI (`adrs new --no-edit "Title"`,
   then fill in the body; `adrs doctor` checks them). Accepted ADRs are not edited; a
   changed decision gets a new ADR that supersedes or amends the old one. See
   [ADR-0001](doc/adr/0001-record-architecture-decisions.md).
4. **Use imperative commit subjects** ("Add …", "Fix …").
5. **Write in British English** in documentation and comments (centre, colour,
   vectorised).

## Quality gates

Every check runs in the git hooks and in CI, see
[ADR-0003](doc/adr/0003-static-analysis-and-quality-gates.md):

```sh
uv run pre-commit run --all-files --hook-stage manual   # everything CI runs
uv run ruff format . && uv run ruff check --fix .       # format and lint
uv run mypy                                              # strict type checking
uv run pytest                                            # tests
```

Fix findings rather than silencing them; when a suppression is unavoidable, use a
specific code and a short reason (`# noqa: S603 - …`). Never bypass the hooks.

## Tests

CI has no camera or display. Test new algorithms on synthetic renders
(`tests/synthetic.py` draws tables, balls, shadows, cushions and a cue) and add real
frames from the table to `tests/data/` when a render cannot show a problem. The server
is tested headless with FastAPI's test client (`tests/test_server.py`).

Recorded clips stay local and out of git. If you have some, measure pipeline changes
with `uv run pooltrace replay <clips> --labels <labels.json>`.

## Web app

The browser app in [`web/`](web/) needs [Node.js](https://nodejs.org/) 22 and
[pnpm](https://pnpm.io/); its dependencies are locked in `web/pnpm-lock.yaml`. Only releases at least 7 days old are
installed (`minimumReleaseAge` in `web/pnpm-workspace.yaml`, `exclude-newer` for the Python
dependencies), so a version floor in `package.json` or `pyproject.toml` must not be newer
than that:

```sh
cd web
pnpm install
pnpm dev            # live-reloading app; start `uv run pooltrace serve` for its API
pnpm test           # Vitest unit and component tests
pnpm build && pnpm e2e   # Playwright against pooltrace serve on a synthetic table
```

`scripts/check-web.sh` runs every web check (Biome, svelte-check, Vitest, the build,
Playwright, `pnpm audit`) and is part of the pre-push hook and CI. When an API route
changes, regenerate the server references and then the app's types with `pnpm types`.

## Documentation

The site is built with MkDocs Material from [`doc/`](doc/) and published from `main` to
GitHub Pages. The CLI and HTTP API references are generated from the code; when you
change a command, an option or a route, regenerate them in the same commit:

```sh
uv run python scripts/gen_reference.py   # write doc/reference/
uv run mkdocs serve                      # preview the site at http://127.0.0.1:8000
```

## Reporting problems

Use the issue templates for bugs and ideas. Report security problems privately, as
described in [SECURITY.md](SECURITY.md).
