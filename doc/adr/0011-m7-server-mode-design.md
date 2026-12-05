---
number: 11
title: M7 server mode design
status: accepted
date: 2026-12-05
links:
- target: 4
  kind: amends
---

# M7 server mode design

## Context and Problem Statement

Milestone M7 ("Server mode") turns pooltrace into a service that any user interface can
drive. Today every task is a separate command with its own flags (`intrinsics`,
`calibrate`, `run`, `record`, `replay`, `measure-table`). Each shows OpenCV windows and
reads keys, the thin GUI shell of [ADR-0004](0004-m0-capture-and-calibration-design.md).
The user wants an app that moves between these tasks without restarting, and that works
from a phone or tablet at the table. The app itself is milestone M8, a browser app in
`web/`.

M7 provides what that app needs:

* `pooltrace serve`: it owns the camera or a clip and runs the live pipeline headless;
* a REST API with an OpenAPI schema, for control and setup;
* a WebSocket stream of the live state;
* MJPEG video streams;
* a minimal test page.

It is reachable on the local network and protected by an access token. This amends
ADR-0004: the GUI shell is no longer the only way to drive the core, and the new shell
can be tested without a display.

## Decision Drivers

* **Separation:** a UI uses only the API and needs nothing else from pooltrace
  ([ADR-0002](0002-initial-prototype-architecture.md#outputs): outputs are plugins).
* **15 fps and under 150 ms** ([ADR-0008](0008-m4-robustness-measurement-and-speed-design.md)):
  clients and video encoding must not slow the pipeline.
* **Data, not pixels:** the state stays in table millimetres, and clients draw it.
* **Tested headless:** the API, the streams and access control are tested in CI from a
  video clip.
* **Local network, but not open:** a phone at the table can connect, and nobody else on
  the network can.
* **The existing commands keep working.**

## Considered Options

* Web framework
  * FastAPI on uvicorn
  * Starlette only
  * The standard library's HTTP server
* Pipeline and server
  * The pipeline in its own thread, publishing snapshots
  * The pipeline as an asyncio task
  * A separate process
* Live state
  * JSON over a WebSocket
  * Server-Sent Events
  * Polling a REST endpoint
* Video
  * MJPEG over HTTP, encoded per stream on demand
  * WebRTC
* Access
  * A random token per start, as a header or query parameter
  * No access control
  * Listen on the laptop only
* Calibration over HTTP
  * Calibration sessions on the server, step by step
  * Upload images and corners in one request
* Long-running work
  * Background jobs in threads, polled for progress
  * A separate process per job
* Files
  * One data directory, with paths confined to it
  * Absolute paths in requests

## Decision Outcome

pooltrace gains a server shell beside the GUI shell. The pipeline runs in an `Engine`
thread and publishes each frame's result as an immutable snapshot. A FastAPI app
reads the snapshots for REST, WebSocket and MJPEG clients.

| Module                | Responsibility                                                          |
| --------------------- | ----------------------------------------------------------------------- |
| `pooltrace.engine`    | Source, pipeline loop, settings, aim, recording, snapshots, timing      |
| `pooltrace.state`     | A snapshot as JSON: balls, cue aim, phase, prediction (table mm)        |
| `pooltrace.setup`     | Camera and table calibration sessions, step by step                     |
| `pooltrace.jobs`      | `replay` and `measure-table` as background jobs with progress           |
| `pooltrace.server`    | The FastAPI app: REST, WebSocket, MJPEG, access, the test page          |
| `pooltrace.cli`       | `pooltrace serve`, besides the existing commands                        |

### Web framework

Chosen option: "FastAPI on uvicorn", because it generates the OpenAPI schema that M8
builds against, validates request bodies, supports WebSockets and streaming responses,
and ships a test client that runs without a network or display.

### Pipeline and server

Chosen option: "The pipeline in its own thread, publishing snapshots", because the
pipeline is synchronous OpenCV and NumPy code that releases the GIL in its heavy calls.
In a thread it runs at its own pace, and a slow client can only miss snapshots, never
hold up a frame.

Settings, aim and recording requests are queued and applied between frames. A
`Snapshot` holds:

* the frame number;
* the capture and publish times;
* the frame itself;
* the table state, the shot view and the shot overlay.

The engine also keeps the time per frame and the latency from capture to publish, and
`/api/status` reports their medians and 95th percentiles. Clips play at their own frame
rate, like a camera, and `--loop` restarts them.

### Live state

Chosen option: "JSON over a WebSocket", because a browser opens one with a line of code,
and the connection can later carry commands too. Each message holds:

* the frame number, the capture time and the publish time;
* the phase and whether the table has settled;
* the balls (id, position, velocity, cue ball, visible);
* the cue aim (direction, locked, elevation);
* the manual aim point;
* the summary line;
* the predicted shot (paths, events with kind, ball, position, other ball or pocket and
  confidence, the ghost ball and the object ball).

All positions are in table millimetres. Clients draw them with
`/api/calibration/projection`, a homography from the table to the camera image at
ball-centre height, fitted to the calibrated camera model.

### Video

Chosen option: "MJPEG over HTTP, encoded per stream on demand", because a browser shows
it in an `<img>` tag, and frames are encoded only while someone is watching.

`/stream/raw.mjpg` serves the camera image. `/stream/overlay.mjpg` serves the image the
`run` command shows, with the overlay drawn. Each stream encodes in its own worker
thread from the latest snapshot. It skips frames it cannot keep up with, and never
slows the pipeline. `width` and `fps` query parameters let a phone ask for less.

### Access

Chosen option: "A random token per start, as a header or query parameter", because a
phone on the network must be able to connect, and anyone else on it must not. Browsers
cannot add headers to `<img>` or WebSocket requests, so the token is accepted either as
`Authorization: Bearer <token>` or as `?token=<token>`.

One ASGI middleware checks every HTTP request and every WebSocket connection, before
any route runs:

* an HTTP request without the token gets a 401;
* a WebSocket without it is closed with code 1008.

`pooltrace serve` listens on all interfaces (`--host`, default `0.0.0.0`). At start-up
it prints the token and the page's address on each network interface. `--token` or
`POOLTRACE_TOKEN` fixes the token, so a bookmarked address keeps working.

### Calibration over HTTP

Chosen option: "Calibration sessions on the server, step by step", because the frames
are already on the server, and each step needs the same feedback the GUI shell gives
today.

Camera calibration:

1. start a session with the pattern and square size;
2. grab views (each reports whether the board was found, and how many views there are);
3. finish: calibrate and save `intrinsics.json`.

Table calibration:

1. detect the outline in the current frame: corners, confidence, reason and a size
   estimate from the cue ball;
2. accept, with the detected or hand-picked corners and a size: build and save
   `calibration.json`, and the engine starts using it.

Clients can show the detected corners over the raw stream, using the corners' pixel
coordinates.

### Long-running work

Chosen option: "Background jobs in threads, polled for progress", because `replay` and
`measure-table` are the existing functions and only need their frames counted.

* `POST /api/jobs/replay` and `POST /api/jobs/measure-table` return a job id.
* `GET /api/jobs/{id}` reports the state (queued, running, done, failed), the progress
  (frames done out of total), and the report text or error.
* `measure-table` also writes its profile.

### Files

Chosen option: "One data directory, with paths confined to it", because a client on the
network must not read or write anywhere else.

`--data-dir` (default: the working directory) holds:

* `clips/` (recordings and clips to replay or measure);
* `profiles/` (table profiles);
* `intrinsics.json` and `calibration.json`.

Requests name files relative to it. A path that resolves outside it is refused.

### Consequences

* Good, because the core can be driven, observed and tested without a display, and M8
  needs nothing but the API.
* Good, because the state is small JSON in table millimetres, so clients draw it at any
  size, and a top-down view needs no video at all.
* Good, because a phone or tablet at the table can be the user interface.
* Bad, because there is a second shell to maintain next to the commands.
* Bad, because MJPEG costs bandwidth and adds tens of milliseconds over Wi-Fi. WebRTC
  remains an option if the measured latency is too high.
* Bad, because anyone who sees the token on the network can control the table view.
  The token is not encrypted (no HTTPS).
* Neutral, because the end-to-end latency to a phone depends on the network, and only
  the server-side part is measured here.

### Confirmation

* Headless tests use a synthetic clip and calibration with the FastAPI test client:
  * every endpoint answers as specified;
  * every REST route, the WebSocket and both video streams refuse requests without the
    token;
  * state messages carry increasing frame numbers and table-millimetre positions;
  * the streams deliver JPEG frames;
  * the test page is served;
  * calibration sessions build a working calibration;
  * jobs report progress and results.
* On the five local clips, with clients reading the state and a video stream: the
  median time per frame is at most 67 ms, and the latency from capture to publish is
  reported.

## Pros and Cons of the Options

### Web framework

#### FastAPI on uvicorn

* Good, because the OpenAPI schema and request validation come from the code.
* Bad, because it adds a web stack of about a dozen packages.

#### Starlette only

* Good, because it is smaller (FastAPI is built on it).
* Bad, because the schema and validation would be written by hand.

#### The standard library's HTTP server

* Good, because it adds nothing.
* Bad, because it has no WebSockets, no async streaming and no schema.

### Pipeline and server

#### The pipeline in its own thread, publishing snapshots

* Good, because the pipeline is unchanged and clients cannot slow it down.
* Bad, because shared state needs a lock and a queue for commands.

#### The pipeline as an asyncio task

* Good, because everything runs on one event loop.
* Bad, because every frame's work would block the loop and every client with it.

#### A separate process

* Good, because it gets its own interpreter and core.
* Bad, because frames would have to be copied between processes.

### Live state

#### JSON over a WebSocket

* Good, because it is two-way and low-latency.
* Bad, because the connection has to be checked and closed by hand.

#### Server-Sent Events

* Good, because it is plain HTTP.
* Bad, because it is one-way only.

#### Polling a REST endpoint

* Good, because it is simplest.
* Bad, because it adds latency and requests.

### Video

#### MJPEG over HTTP, encoded per stream on demand

* Good, because browsers show it with no code, and it costs nothing when nobody watches.
* Bad, because it uses more bandwidth than a video codec and adds latency.

#### WebRTC

* Good, because it has the lowest latency and uses little bandwidth.
* Bad, because it needs signalling, a codec stack and much more code.

### Access

#### A random token per start, as a header or query parameter

* Good, because it keeps out others on the network and works for images and
  WebSockets.
* Bad, because a token in a URL can end up in a browser's history.

#### No access control

* Good, because it is simplest.
* Bad, because anyone on the network could control and watch the camera.

#### Listen on the laptop only

* Good, because nothing is exposed.
* Bad, because the phone or tablet at the table could not connect.

### Calibration over HTTP

#### Calibration sessions on the server, step by step

* Good, because it matches the existing flows and uses the server's own frames.
* Bad, because the server keeps per-session state.

#### Upload images and corners in one request

* Good, because the server holds no state.
* Bad, because clients would have to grab frames themselves and lose the step-by-step
  feedback.

### Long-running work

#### Background jobs in threads, polled for progress

* Good, because it reuses the existing functions.
* Bad, because a job shares the CPU with the live pipeline.

#### A separate process per job

* Good, because a job could not slow the pipeline's thread.
* Bad, because progress and results would cross process boundaries.

### Files

#### One data directory, with paths confined to it

* Good, because a client cannot reach other files.
* Bad, because files elsewhere have to be copied or linked into it.

#### Absolute paths in requests

* Good, because it is flexible.
* Bad, because any client could read or overwrite any file the server can.

## More Information

* Amends [ADR-0004](0004-m0-capture-and-calibration-design.md): its OpenCV GUI shell
  stays for the commands, and this server shell is added beside it.
* FastAPI: <https://fastapi.tiangolo.com/>. MJPEG is a `multipart/x-mixed-replace`
  HTTP response of JPEG frames.
