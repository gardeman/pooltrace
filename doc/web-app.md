# Web app

The pooltrace web app is a single-page app in [`web/`](../web/) that runs in any modern
browser, on a phone at the table as well as on a laptop. It uses nothing but the
[HTTP API](reference/http-api.md) of `pooltrace serve`, which also serves it
([ADR-0013](adr/0013-m8-web-ui-design.md)). This page is the site map and UX plan that
was agreed before the app was built, updated to what was built.

![The Play screen on a laptop: the camera view with the prediction drawn over it, the top-down table beside it, the summary line and the shot panel](images/web-play.jpg)

## Build and serve

```sh
cd web
pnpm install
pnpm build              # writes web/dist/
cd ..
uv run pooltrace serve  # serves web/dist/ at / (or --web-dir DIR)
```

Open the address `pooltrace serve` prints (`http://<laptop>:8000/?token=…`). The app
keeps the token in the browser and removes it from the address bar. Without the token
it shows the Connect screen. Without a build, `pooltrace serve` shows its simple test
page with a hint to build the app.

For development, `pnpm dev` serves the app with live reloading and forwards the API to a
`pooltrace serve` running on port 8000.

## Who uses it, where

| Who | Where | Device | Needs |
| --- | --- | --- | --- |
| Player | at the table, cue in hand | phone, often one-handed | the prediction, big and fast; speed and spin in two taps |
| Spectator or coach | beside the table | tablet or laptop | the live view with the prediction, the top-down view |
| Set-up person | once per camera, once per table | laptop or tablet | guided calibration with clear feedback |
| Developer | at a desk | laptop | clips, replay scores, table measurement, timing |

### Principles

1. **The live view comes first.** The app opens on Play, and everything else is one tap
   away.
2. **Usable one-handed in a dim room.** The app is dark, with touch targets of at least
   48 px and the navigation at the bottom on phones.
3. **The state stays honest.** The status strip always shows the connection, the
   latency, the phase and any recording. A stale view is marked and its prediction is
   hidden.
4. **No dead ends.** Every blocked state says why and links to the fix.
5. **Data, not pixels.** The prediction is drawn by the app from the WebSocket state,
   over the raw video or on a top-down table.

## Site map

```text
Connect (token)                     shown when no valid token is stored
│
├── Play  #/play (default)          live view + prediction
│   ├── view: camera │ top-down │ both
│   ├── shot panel                  speed, cue-tip offset, model
│   └── record                      start/stop a clip
│
├── Setup  #/setup/…                in order; Table shows "done" when calibrated
│   ├── 1 Source                    webcams found (GET /api/cameras) or a clip
│   ├── 2 Camera                    checkerboard views → intrinsics
│   ├── 3 Table                     detect outline → drag corners → size → save
│   ├── 4 Profile                   choose a table profile; measure one from clips
│   └── Calibrations                switch between saved calibrations
│
├── Review  #/review/…              away from the table
│   ├── Clips                       list; play a clip as the source
│   ├── Replay                      score clips against labels (job)
│   └── Measure table               fit a profile from clips (job)
│
├── Jobs  #/jobs[/ID]               progress and reports; a badge while one runs
│
└── Status  #/status                connection, source, calibration, drift, settings,
                                    timing, links to this documentation
```

Navigation is a bottom tab bar on phones and a side rail from 768 px wide. A status strip
and the state banners sit above every screen.

## Screens

### Play

The camera view shows the raw MJPEG video with the live state drawn over it. The drawing
uses the projection from `GET /api/calibration/projection`, a homography from table
millimetres at ball-centre height to camera pixels:

- every ball, with the cue ball in white;
- the cue ball's path in white and the object ball's in cyan;
- a thin ring for the ghost ball and a thick ring where each ball stops;
- a disc on a pocket for a pot, and a cross for a miss;
- events that a 1° aim error would change, in orange;
- the whole prediction faint while the cue's aim is not locked.

The top-down view draws the same state on a table, without video.

To aim, click or tap the cloth. Right-click, or **Clear aim**, clears it.

The **shot panel** sets:

- the speed, with a slider (0.5–6 m/s) and presets (soft, medium, firm, break);
- the cue-tip offset, by dragging on the drawn cue ball (up for follow, down for draw,
  sideways for side, within ±0.5 ball radii);
- the model.

Changes made in quick succession are sent together. Every state message carries the
settings, so other clients see a change within a frame.

<img src="../images/web-phone.jpg" alt="The Play screen on a 390 px wide phone: the status strip, the camera view with the prediction, the summary, the view and record buttons, the speed slider and presets, the cue-tip picker, and the bottom tab bar" width="300">

### Setup → Table

**Detect table** finds the playfield in the current frame (`/api/setup/table/detect`)
and draws its corners on the frame. Drag a corner if it is off. Choose the size (it is
estimated from the cue ball) and save (`/api/setup/table/accept`). The engine then uses
the new calibration.

![Setup, Table step: the detected playfield outline with four draggable corner handles over the camera frame, and the detection confidence](images/web-setup-table.jpg)

### Setup → Camera

Start a session with the checkerboard's pattern and square size, then hold the printed
board in different positions and press **Grab view**. Each grab says whether the board was
found. After five views, **Calibrate** saves the intrinsics and shows the RMS error.

### Review and Jobs

- Choose clips and a labels file (`GET /api/labels`) to start a replay job, or clips and
  an output file for a measure-table job. How to play the shots for measuring a table
  is described in [Recording clips for measuring a table](usage.md#recording-clips-for-measuring-a-table).
- The job's page shows its progress in frames and, when it is done, its report.

![A finished replay job: its progress bar full, 90 of 90 frames, and the report](images/web-job.jpg)

## States

| State | Where it shows | What the user can do |
| --- | --- | --- |
| No or wrong token | Connect screen, with the reason | enter the token `pooltrace serve` printed |
| Server unreachable or reconnecting | red status strip, "stale" on the view, prediction hidden | wait: the app reconnects by itself |
| Not calibrated | banner on every screen | **Calibrate the table** (Setup → Table) |
| Drift warning | banner | **Recalibrate the table** |
| Clip ended or engine failed | banner with the error | **Choose a source** |
| Shot in progress | banner; the prediction is hidden | nothing: it returns when the balls settle |
| Job running | banner with the progress, a badge on Jobs | **Open** the job |

### When something is missing or misconfigured

The onboarding tests (`web/e2e/onboarding.spec.ts`) start `pooltrace serve` in five states
(`web/e2e/serve_fixture.py --scenario`) and check that each screen says what is wrong and
offers the way out. What the user sees:

| Start | What the user sees | Way out |
| --- | --- | --- |
| The webcam cannot be opened | banner "The engine stopped: could not open camera 0" | **Choose a source**: a clip or another webcam; the engine stays up and takes it |
| No webcam found | "No webcam found. Check that the camera is plugged in and not in use by another app; on a Mac, allow the terminal that runs pooltrace serve to use the camera." | the same steps, then **Find webcams** again |
| No `calibration.json` | banner "Not calibrated" and "Not calibrated" under the view | **Calibrate the table** |
| No `intrinsics.json` | Setup → Table: the error names the file | **Calibrate the camera first** (Setup → Camera) |
| No camera frame | Setup → Table: "No camera frame yet" | **Choose a source** |
| No clips | Review: "No clips in the data directory." on every tab | **Record one on Play** |
| A job names a file that is not there | Review: the message names the file | fix the name and start again |
| No or wrong token | Connect screen, with what to enter | the token or link `pooltrace serve` printed |
| The calibrated table size does not match the table in view | nothing yet ([#23](https://github.com/gardeman/pooltrace/issues/23)) | check the size on Setup → Table |

## API additions for the app

M8 added four endpoints to `pooltrace serve`:

- `GET /api/cameras`: the webcams that open, without reopening the one in use.
- `GET /api/labels`: shot-label files for replay.
- `GET /api/frame.jpg`: the latest frame, for the calibration screens.
- The settings and a settings version in every `/ws/state` message.

## Technology and checks

| | |
| --- | --- |
| Stack | Svelte 5, Vite, TypeScript 5.9, pnpm |
| API types | generated from [`openapi.json`](reference/openapi.json) (`pnpm types`), checked for staleness |
| Lint and format | Biome |
| Type checking | `svelte-check` |
| Unit and component tests | Vitest with happy-dom: drawing, projection, tip picker, routing, token, API client, reconnection, every state above |
| End to end | Playwright in headless Chromium against `pooltrace serve` on a synthetic table (`web/e2e/serve_fixture.py`): connecting, Play, shot settings, table calibration, a job, and the phone layout. The screenshots on this page come from these tests. |
| Dependencies | `pnpm audit`, Dependabot |

`scripts/check-web.sh` runs all of them before every push and in CI.
