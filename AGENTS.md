# AGENTS.md

Guidance for AI coding agents working in this repository. This is the single source
of truth for agent instructions; harness-specific files (e.g. `CLAUDE.md`) only point
here.

## Project

pooltrace: live shot prediction for pool from a fixed, angled ceiling webcam.

- **Status:** specification / pre-prototype. There is no code, build or test setup
  yet. When they are added, document the commands here.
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

## Domain conventions

- Internal state (ball positions, aim, predicted paths) uses top-down table
  coordinates in millimetres. Convert to camera pixels only for rendering.
- Pool balls are 57.15 mm in diameter; ball centres sit 28.6 mm above the cloth.

## Writing and git

- Write documentation in English with British spelling (centre, colour, vectorised),
  matching the existing docs.
- Never commit directly to `main`; work on a branch and merge through a PR.
- Use imperative commit subjects ("Add …", "Fix …").
