---
number: 12
title: Documentation site and community standards
status: accepted
date: 2026-12-05
---

# Documentation site and community standards

## Context and Problem Statement

pooltrace is public on GitHub, but it is documented only by its README, AGENTS.md and
the ADRs. Seven commands and, since M7
([ADR-0011](0011-m7-server-mode-design.md)), an HTTP API with about 25 routes are
described only in help texts and the generated OpenAPI schema.

GitHub's community profile scored 14%: there was no license, no contributing guide,
no code of conduct, and no issue or pull request templates. Without a license,
nobody may legally reuse the code.

This decision covers:

* the license;
* where documentation is written and published;
* how the command and API references stay true to the code;
* the community files and contacts.

## Decision Drivers

* **Correct references:** the CLI and API documentation must not drift from the code
  (the same "measured, not assumed" spirit as
  [ADR-0003](0003-static-analysis-and-quality-gates.md)'s gates).
* **One source per text:** the README, ADRs and contributing guide are not copied
  into a second tree.
* **Free, public hosting** with no server to run.
* **No personal contact details** in the repository.
* **The ADR rules hold** ([ADR-0001](0001-record-architecture-decisions.md)):
  accepted ADRs are not edited to suit the site.

## Considered Options

* License
  * MIT
  * Apache-2.0
  * GPL-3.0
  * All rights reserved
* Docs tool
  * MkDocs Material
  * Sphinx
* Where the docs live
  * `doc/` as the MkDocs docs directory
  * A separate `docs/` tree with copies
* Reference pages
  * Generated Markdown from the parser and the OpenAPI schema, committed and checked
  * Rendered in the browser from the schema (Swagger UI or Redoc)
  * Written by hand
* Publishing
  * GitHub Pages from a GitHub Actions workflow
  * A `gh-pages` branch
* Contacts
  * GitHub only
  * An email address

## Decision Outcome

| Piece                              | Where                                                        |
| ---------------------------------- | ------------------------------------------------------------ |
| Site configuration                 | `mkdocs.yml` (Material theme), `doc/` as the docs directory  |
| Guide pages                        | `doc/index.md`, `getting-started.md`, `usage.md`, `server.md` |
| Generated references               | `doc/reference/cli.md`, `doc/reference/http-api.md`, `doc/reference/openapi.json` |
| Generator and sync check           | `scripts/gen_reference.py` (`--check`)                        |
| Links out of `doc/`                | `scripts/mkdocs_hooks.py`                                     |
| Publishing                         | `.github/workflows/docs.yml` to GitHub Pages                  |
| License and community files        | `LICENSE`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `.github/ISSUE_TEMPLATE/`, `.github/pull_request_template.md` |

### License

Chosen option: "MIT", because it is the shortest permissive license and the user's
choice. Every runtime dependency is permissive (MIT, BSD or Apache-2.0; OpenCV's wheels
bundle FFmpeg under the LGPL), and pip installs them from their own authors. So the
dependencies do not constrain pooltrace's license.

The copyright line reads "the pooltrace authors". `pyproject.toml` declares
`license = "MIT"` and `license-files = ["LICENSE"]`.

### Docs tool

Chosen option: "MkDocs Material", because the existing documentation is Markdown, and
Material gives search, navigation and dark mode with a few lines of configuration.

### Where the docs live

Chosen option: "`doc/` as the MkDocs docs directory", because the ADRs and images are
already there and become pages as they are.

* Root files (the contributing guide, the code of conduct) are included with the
  snippets extension rather than copied.
* Links that leave `doc/`, such as the ADRs' links to `../../README.md`, are rewritten by
  a build hook into links to the file on GitHub. Accepted ADRs stay untouched.
* `mkdocs build --strict` refuses any other broken link.

### Reference pages

Chosen option: "Generated Markdown from the parser and the OpenAPI schema, committed
and checked", because the pages are then searchable, readable in the repository and
need no JavaScript.

`scripts/gen_reference.py` writes:

* every command's usage and options, from `cli.build_parser()`;
* every path of the API, from the `openapi()` schema of `create_app()`, exported without a camera or
  a running server: an engine that is never started is enough;
* the raw `openapi.json`, for tools.

`--check` regenerates in memory and fails with a diff when a committed page differs. It
runs in the pre-push hook and in CI (ADR-0003's manual stage), together with
`mkdocs build --strict`.

### Publishing

Chosen option: "GitHub Pages from a GitHub Actions workflow", because it needs no
build output in git, and the deployment is tied to `main`.

* The `docs` workflow builds the site on every push to `main` and deploys it with the
  official Pages actions, pinned by commit like every other action.
* Pull requests build it through the CI checks, so a broken site cannot be merged.
* The site is at <https://gardeman.github.io/pooltrace/>.

### Contacts

Chosen option: "GitHub only", because the repository should hold no personal contact
details.

* Security reports go through GitHub's private vulnerability reporting, enabled for
  the repository.
* Conduct reports go to the maintainer through GitHub (`CODE_OF_CONDUCT.md`,
  Contributor Covenant 2.1).

### Consequences

* Good, because the CLI and API references are rebuilt from the code and cannot drift
  without a failing check.
* Good, because the ADRs, the contributing guide and the README previews are written
  once and published as they are.
* Good, because the project has a license, and GitHub's community profile lists every
  recommended file.
* Bad, because a change to a command or route needs the reference regenerated
  (`uv run python scripts/gen_reference.py`) in the same commit.
* Bad, because the site is published only from `main`; a pull request's site is
  checked by the build but not hosted.
* Neutral, because the guide pages repeat parts of the README in more depth; the README
  stays the short overview.
* Neutral, because MkDocs Material announces its end of life on 5 May 2027, with
  critical fixes until then. Its maintained successor, Zensical, from the same team,
  reads the same `mkdocs.yml` and Markdown. Moving to it later changes the build
  command, not the pages.

### Confirmation

* `uv run mkdocs build --strict` builds the site without warnings, and
  `scripts/gen_reference.py --check` passes, both in the pre-push hook and in CI.
* The generated CLI page lists every command and option, and the API page every path
  of the schema.
* After the merge, the site is served on GitHub Pages and the community profile lists
  every file.

## Pros and Cons of the Options

### License

#### MIT

* Good, because it is short, widely understood and permissive.
* Bad, because it has no explicit patent grant.

#### Apache-2.0

* Good, because it adds a patent grant and matches pooltool and OpenCV.
* Bad, because it is longer and has NOTICE rules.

#### GPL-3.0

* Good, because changed versions must stay open.
* Bad, because it keeps others from building closed products on it, which is not a
  goal here.

#### All rights reserved

* Good, because it keeps every right.
* Bad, because nobody may reuse or contribute, which defeats a public repository.

### Docs tool

#### MkDocs Material

* Good, because it is Markdown, has little configuration and good search.
* Bad, because generated Python API reference would need a plugin (not needed now), and
  it reaches end of life in May 2027 (its successor reads the same configuration).

#### Sphinx

* Good, because it is the classic for Python API reference.
* Bad, because it needs reStructuredText or MyST and more configuration.

### Where the docs live

#### `doc/` as the MkDocs docs directory

* Good, because the ADRs and images are published without copies.
* Bad, because links that leave `doc/` need a build hook.

#### A separate `docs/` tree with copies

* Good, because the site's tree is self-contained.
* Bad, because copies drift.

### Reference pages

#### Generated Markdown from the parser and the OpenAPI schema, committed and checked

* Good, because it is searchable, reviewable in diffs and checked against the code.
* Bad, because it has to be regenerated with each change.

#### Rendered in the browser from the schema (Swagger UI or Redoc)

* Good, because it is interactive.
* Bad, because it needs third-party JavaScript, is not in the site search, and does
  not cover the CLI.

#### Written by hand

* Good, because it gives the most freedom.
* Bad, because it drifts from the code.

### Publishing

#### GitHub Pages from a GitHub Actions workflow

* Good, because no build output is committed, and deployment is tied to `main`.
* Bad, because the repository needs Pages enabled for Actions.

#### A `gh-pages` branch

* Good, because it is the older, well-known way.
* Bad, because a branch full of generated files is pushed on every change.

### Contacts

#### GitHub only

* Good, because there are no personal details in the repository.
* Bad, because a conduct report has to start on GitHub.

#### An email address

* Good, because it is private and familiar.
* Bad, because it publishes a personal address.

## More Information

* MkDocs Material: <https://squidfunk.github.io/mkdocs-material/>.
* Contributor Covenant 2.1: <https://www.contributor-covenant.org/version/2/1/code_of_conduct/>.
* GitHub's community profile:
  <https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions>.
