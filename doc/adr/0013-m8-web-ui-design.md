---
number: 13
title: M8 web UI design
status: accepted
date: 2026-12-05
---

# M8 web UI design

## Context and Problem Statement

Milestone M8 ("Web UI") is the browser app that M7 prepared for
([ADR-0011](0011-m7-server-mode-design.md)). A player uses it on a phone at the table,
a spectator on a tablet or laptop, and the set-up person and developer on a laptop.

The site map, screens and states were agreed with the user before any code, in the
plan that is now the documentation site's [Web app](../web-app.md) page. The user also
decided three things:

* **Stack:** Svelte 5 + Vite + TypeScript.
* **Serving:** `pooltrace serve` serves the built app.
* **Scope:** all screens in M8.

This ADR records those decisions and the rest of the design. It covers the tooling,
how the app draws the live state, the four small API additions the plan found, and
how the app is tested and checked like the Python code
([ADR-0003](0003-static-analysis-and-quality-gates.md)).

## Decision Drivers

* **The live view is fast and honest:** the prediction is drawn from each state
  message, and stale or disconnected states are visible.
* **Phone first:** small bundles, one hand, a dim room.
* **The API is the only contract:** the app uses nothing but the M7 API, and its
  types follow the schema.
* **Tested like the rest:** the app is checked in the git hooks and CI, including
  end-to-end tests against a real `pooltrace serve`, without a camera.
* **One address and one token** for the server and the app.

## Considered Options

* Front-end stack
  * Svelte 5 + Vite + TypeScript
  * React + Vite + TypeScript
  * Vue 3 + Vite + TypeScript
  * Vanilla TypeScript with Lit
* Package manager
  * pnpm
  * npm
* Serving the app
  * `pooltrace serve` serves the built app at `/`
  * A separate static server
* Routing
  * Hash routes
  * History routes with a server fallback
* Drawing the live state
  * The client draws the state over the raw video
  * The server's overlay stream
* API types
  * Generated from the OpenAPI schema and checked
  * Written by hand
* Tests
  * Vitest for units and components, Playwright end to end against `pooltrace serve`
  * Unit tests only
* Lint and format
  * Biome
  * ESLint and Prettier
* Webcam list
  * Probe camera indexes with OpenCV
  * Ask the operating system
* Settings in the live state
  * The settings and a version number in every state message
  * A separate event stream

## Decision Outcome

| Piece                         | Where                                                          |
| ----------------------------- | -------------------------------------------------------------- |
| The app                       | `web/` (Svelte 5 + Vite + TypeScript, pnpm)                    |
| Routes and screens            | `web/src/routes/`: Connect, Play, Setup, Review, Jobs, Status   |
| API client and types          | `web/src/lib/api.ts`, `web/src/lib/api-types.ts` (generated)    |
| Live state and drawing        | `web/src/lib/live.svelte.ts`, `web/src/lib/draw.ts`             |
| Serving                       | `pooltrace serve --web-dir` (default `web/dist`)                |
| API additions                 | `/api/cameras`, `/api/labels`, `/api/frame.jpg`, settings in `/ws/state` |
| Checks                        | `scripts/check-web.sh` in the pre-commit configuration         |

### Front-end stack

Chosen option: "Svelte 5 + Vite + TypeScript", because it is the user's choice. Its
small bundles and plain reactive state suit a canvas-heavy live view on phones.

* TypeScript is pinned to 5.9, which openapi-typescript supports. The scaffold's 6.0
  would leave a peer-dependency mismatch.
* Unit tests use happy-dom, because jsdom's current release needs a newer Node 22
  than this machine has.

### Package manager

Chosen option: "pnpm", because it is installed, strict about undeclared dependencies,
and its lockfile is reproducible. Dependabot keeps `web/` up to date.

### Serving the app

Chosen option: "`pooltrace serve` serves the built app at `/`", because one address and
one token is what a player at the table needs.

* `pnpm build` writes `web/dist/`, which is not committed.
* `pooltrace serve --web-dir DIR` (default `web/dist`) serves it.
* Without a build, the M7 test page (which needs the token) is shown, with a line
  saying how to build the app.
* The app's own static files (`/`, `/assets/…`, the icon) are served **without** the
  token. They hold no data, and a browser without a token must reach the Connect
  screen. Everything else still needs the token: the API, the WebSocket, the streams
  and the schema, even if a file of the same name were in the build.
* The printed `?token=` link opens the app. The app then keeps the token in the
  browser's local storage and removes it from the address bar.

### Routing

Chosen option: "Hash routes", because the server then needs no fallback for deep links
(`#/play`, `#/setup/table`, `#/review/clips`, `#/jobs/ID`, `#/status`). A small router
in the app maps the hash to a screen.

### Drawing the live state

Chosen option: "The client draws the state over the raw video", because the state is
already in table millimetres at 25 frames a second. Drawing it in the browser:

* costs the server nothing;
* keeps the prediction sharp at any screen size;
* allows a top-down view with no video at all.

The camera view applies the ball-plane homography from `/api/calibration/projection`.
Ball radii come from the same mapping, and stop rings, ghost balls, pots, misses and
dimming follow the overlay of [ADR-0006](0006-m2-shot-prediction-and-manual-aim-design.md).

### API types

Chosen option: "Generated from the OpenAPI schema and checked", because then the app
and the server cannot disagree unnoticed.

* `openapi-typescript` turns `doc/reference/openapi.json` (itself generated and checked,
  [ADR-0012](0012-documentation-site-and-community-standards.md)) into `api-types.ts`.
* The check regenerates it and fails on any difference.
* The WebSocket messages are not in the schema, so their types are written in
  `live.svelte.ts` next to `state.py`'s description of them.

### Tests

Chosen option: "Vitest for units and components, Playwright end to end against `pooltrace
serve`", because the risky parts are the drawing maths and the interplay with the
real server.

* **Vitest** covers the projection, the drawing, the tip picker, routing, the token
  handling, and each state of the plan as a component.
* **Playwright** starts `pooltrace serve` on a synthetic clip rendered by
  `tests/synthetic.py`, calibrated by detecting its outline as a user would (so the
  drift check agrees), then drives headless Chromium through:
  * connecting (and a wrong token);
  * Play: the live state drawn, and aiming by a click;
  * the shot settings;
  * a table calibration step;
  * a job;
  * the phone layout at 390 px.
* With `SCREENSHOTS_DIR` set, the same tests take the documentation's screenshots.

### Lint and format

Chosen option: "Biome", because one fast tool both formats and lints TypeScript,
JavaScript and JSON, like ruff does for Python.

`scripts/check-web.sh` runs, in order:

1. the type staleness check;
2. Biome;
3. `svelte-check`;
4. Vitest;
5. the build;
6. Playwright;
7. `pnpm audit`.

It is a pre-push and manual-stage hook, so it runs before every push and in CI.

### Webcam list

Chosen option: "Probe camera indexes with OpenCV", because it is the API that
`pooltrace` already opens cameras with, and it works the same on Linux and macOS.

* `GET /api/cameras` tries indexes 0–9 and lists those that open, with their frame
  size.
* The camera the engine is using is listed as in use rather than opened twice.

### Settings in the live state

Chosen option: "The settings and a version number in every state message", because
every client then sees a change made by another client within one frame, with no
second connection. The version goes up on every change.

The other two additions:

* `GET /api/labels` lists the shot-label files in the data directory: JSON files with
  `shots` and `calibration`.
* `GET /api/frame.jpg` returns the latest frame as one JPEG.

### Consequences

* Good, because the whole system is usable from a phone, and each screen follows the
  agreed plan.
* Good, because the app, its types and the server are checked together in CI,
  including a real browser against a real server.
* Bad, because the project now has a second toolchain (Node 22, pnpm) and the
  Playwright browser download (about 125 MB) for development and CI.
* Bad, because `pooltrace serve` shows only the test page until the app has been built
  with `pnpm build`.
* Neutral, because the camera list opens each free camera briefly when it is asked for.

### Confirmation

* Vitest and Playwright pass in `scripts/check-web.sh`, before push and in CI.
* The type check fails on a stale `api-types.ts`.
* Headless server tests cover the four API additions and the serving of the app.
* With the app open on Play, `pooltrace serve` keeps a median time per frame of at
  most 67 ms on the five local clips.

## Pros and Cons of the Options

### Front-end stack

#### Svelte 5 + Vite + TypeScript

* Good, because it has small bundles and little boilerplate.
* Bad, because its ecosystem is smaller than React's.

#### React + Vite + TypeScript

* Good, because it has the largest ecosystem.
* Bad, because it needs more boilerplate and ships larger bundles.

#### Vue 3 + Vite + TypeScript

* Good, because it is approachable.
* Bad, because it has no particular edge for this app.

#### Vanilla TypeScript with Lit

* Good, because there is no framework.
* Bad, because more state handling is written by hand.

### Package manager

#### pnpm

* Good, because it is strict and fast, with a reproducible lockfile.
* Bad, because contributors need pnpm installed.

#### npm

* Good, because it ships with Node.
* Bad, because it is looser about undeclared dependencies.

### Serving the app

#### `pooltrace serve` serves the built app at `/`

* Good, because it means one address and one token.
* Bad, because the app has to be built before serving.

#### A separate static server

* Good, because the app and the server are fully decoupled.
* Bad, because it means two addresses, cross-origin requests and the token twice.

### Routing

#### Hash routes

* Good, because no server fallback is needed and deep links work.
* Bad, because the addresses contain `#`.

#### History routes with a server fallback

* Good, because the addresses are cleaner.
* Bad, because the server has to send the app for every unknown path.

### Drawing the live state

#### The client draws the state over the raw video

* Good, because it costs the server nothing and stays sharp at any size.
* Bad, because the drawing exists twice: in the overlay module and in the app.

#### The server's overlay stream

* Good, because it is already built.
* Bad, because the server has to draw and encode for every client, and the image
  blurs when scaled.

### API types

#### Generated from the OpenAPI schema and checked

* Good, because the app and the server cannot drift unnoticed.
* Bad, because it is one more generated file.

#### Written by hand

* Good, because it is simple.
* Bad, because the types drift.

### Tests

#### Vitest for units and components, Playwright end to end against `pooltrace serve`

* Good, because it covers the maths and the real interplay.
* Bad, because end-to-end tests are slower and need a browser download.

#### Unit tests only

* Good, because it is fast.
* Bad, because it misses the integration, which is where the app can break.

### Lint and format

#### Biome

* Good, because it is one fast tool for formatting and linting.
* Bad, because it has fewer rules than ESLint's plugins.

#### ESLint and Prettier

* Good, because it is the most common pair.
* Bad, because it means two tools and more configuration.

### Webcam list

#### Probe camera indexes with OpenCV

* Good, because it works the same on every platform pooltrace runs on.
* Bad, because it opens each free camera briefly.

#### Ask the operating system

* Good, because it gives names and no probing.
* Bad, because it needs separate code for Linux and macOS.

### Settings in the live state

#### The settings and a version number in every state message

* Good, because every client sees a change within one frame.
* Bad, because every message is a little larger.

#### A separate event stream

* Good, because the state messages stay smaller.
* Bad, because clients need a second connection.

## More Information

* The agreed plan: [Web app](../web-app.md).
* Svelte: <https://svelte.dev/>; Vite: <https://vite.dev/>; Playwright:
  <https://playwright.dev/>; Biome: <https://biomejs.dev/>.
