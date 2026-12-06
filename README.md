# pooltrace

Live shot prediction for pool. A webcam watches the table; pooltrace detects the
balls and the cue stick, predicts what happens if the player shoots along the current
aim, and draws the predicted paths, collisions, cushion bounces and pocket outcomes
over the video in real time.

**Documentation:** <https://gardeman.github.io/pooltrace/>: getting started, usage,
server mode, the CLI and HTTP API references, and the architecture decisions.

Status: **prototype, milestone M8 (web UI).** The live feed, table calibration, ball
detection and tracking, cue detection and shot prediction with a physics engine (speed
and spin set by the user) work, recorded clips can be scored with `pooltrace replay`, a
table's cloth and cushions are measured into a table profile, and `pooltrace serve`
runs it all headless for the browser app in `web/`, on a phone at the table or a laptop.

## What it looks like

![The live view while a player aims: every ball ringed and numbered, the cue's line locked on the cue ball, the predicted cue-ball path in white to a ghost ball at ball 11 where the cue ball stops, that ball's path in cyan off a cushion to where it stops, and the top-down view inset](doc/images/live-view.jpg)

The player is lining up a shot. pooltrace has found every ball (magenta rings, the cue
ball in white) and the cue (yellow line, "locked" once the aim is steady). It predicts
the shot with a physics simulation: the cue ball's path in white to the ghost ball where
it meets ball 11, and ball 11's path in cyan off the bottom cushion. A ring marks where
each ball comes to rest; at this speed and with a centre hit the cue ball stops close to
the contact. The line at the bottom names the ball hit, how sure the prediction is and
the shot settings (1.50 m/s, centre hit); the top-down view is a second window in the
app, inset here.

![The same shot as an animation: the aim, then the stroke, after which the prediction is hidden until the balls have settled](doc/images/aim-and-shot.gif)

Once the cue ball is struck the prediction is hidden until the table settles. Both
images are the app's own output on a recorded test clip (`clips/m1/shot3.mp4`, not in
git), with the camera's field of view assumed rather than calibrated; the animation is
reduced in size and colour.

## Usage

Requires [uv](https://docs.astral.sh/uv/) and Python 3.13 (uv installs it; the physics
engine, [pooltool](https://github.com/ekiefl/pooltool), does not support 3.14 yet). The
first start after installing waits about 20 s while the physics compiles. The
calibration design is in
[ADR-0004](doc/adr/0004-m0-capture-and-calibration-design.md).

```sh
uv sync

# 1. Once per camera: print doc/checkerboard-9x6-25mm.pdf at 100% (A4), mount it
#    flat and hold it in front of the webcam; space grabs a view, enter calibrates
#    after 5 or more views.
uv run pooltrace intrinsics --pattern 9x6 --square-mm 25

# 2. Calibrate the table: put the cue ball on the table, confirm the detected
#    outline with enter (or press m and click the 4 corners), then confirm the size.
uv run pooltrace calibrate

# 3. Live view: checks the calibration still matches, then shows the camera view
#    with the outline and every ball (numbered; the cue ball ringed in white) and a
#    top-down view, and says whether the table has settled. q quits.
uv run pooltrace run
```

While a player aims, the cue at the cue ball gives the aim: the detected shaft is
marked in yellow, and the prediction is drawn faintly until the aim is steady
("locked"). The cue's elevation cannot be seen from one camera, so it is assumed
(`--cue-elevation DEG`, default 10°); a wrong elevation turns the aim by up to about a
degree per degree of error, see
[ADR-0007](doc/adr/0007-m3-cue-detection-and-aim-design.md). The prediction uses the
last settled positions, stays up while the player leans over the table, and is hidden
once a ball moves, until the table has settled again.

Without a cue at the cue ball, aim with the mouse: press and drag the left mouse button
in either window, and the cue ball is shot from its centre through the mouse point. `,` and `.` turn the aim by 0.1°, `<` and `>`
by 1°, and `c` clears it. While the table is settled the predicted shot is drawn: the
cue ball's path in white, the object ball's in cyan, a ring for each ghost ball, a
light green disc on a pocket for a pot and a red cross for a miss. Events that a 1° aim
error would change are orange, and a line at the bottom names the ball hit and the pot
with their confidence.

The prediction is a physics simulation (pooltool, with the rolling resistance and
cushion bounce measured on this table): balls slow down, follow and draw act after
contact, side spin changes the angles off cushions, and a thick ring shows where each
ball stops. The camera cannot see how hard or where on the ball you will hit, so set it:
`[` and `]` change the cue ball's speed (0.5–6 m/s, starting at 1.5), `w` and `x` move the
tip up (follow) and down (draw), `a` and `d` left and right (side), and `r` returns to a
centre hit; the settings are shown at the end of the bottom line. `--model geometric`
uses the earlier geometric model instead (directions only). See
[ADR-0009](doc/adr/0009-m5-physical-model-design.md) and, for the geometric model,
[ADR-0006](doc/adr/0006-m2-shot-prediction-and-manual-aim-design.md).

How the table plays comes from a table profile: a TOML file with the playfield size, the
pocket and cushion geometry, the cloth's rolling resistance and the cushions'
restitution, see [ADR-0010](doc/adr/0010-m6-table-profiles-design.md). Without
`--profile` the shipped one is used
([`src/pooltrace/profiles/default.toml`](src/pooltrace/profiles/default.toml), the 7 ft
table of the test clips). For another table, copy it, set the size and pocket sizes, and
measure the cloth and cushions from clips of balls rolling to a stop and bouncing off
cushions; every roll and bounce is listed, and the new profile is written with the two
measured values:

```sh
uv run pooltrace measure-table clips/table/*.mp4 --calibration calibration.json --out club.toml
uv run pooltrace run --profile club.toml
```

A profile for another size of table than the calibrated one is refused. Measuring
searches every frame for balls, so it takes several minutes per minute of video.

Use `--camera N` before the command to pick another webcam, for example
`uv run pooltrace --camera 1 run`.
`uv run pooltrace run --video clip.mp4` plays a recorded clip instead of the webcam, and
`--no-balls` shows the calibrated views without ball detection. Ball detection and
tracking are described in [ADR-0005](doc/adr/0005-m1-ball-detection-and-tracking-design.md).

Record raw clips at the table, for development and tests away from it. Recording
first measures the frame rate the webcam really delivers (about a second), and keeps
clips in real time even if the computer falls behind. `.mp4` clips use H.264 where
OpenCV can write it:

```sh
# Raw webcam clip at the calibrated size; s saves a still (clips/shot1-still-001.png), q stops.
uv run pooltrace record clips/shot1.mp4
# Or record while watching the live view.
uv run pooltrace run --record clips/shot2.mp4
```

Score recorded clips: `pooltrace replay` runs the live pipeline over each clip (without
windows) and, for each labelled shot, reports when the shot phase started against the
stroke, the cue's aim against where the cue ball went, the predicted first contact and
object-ball direction, whether the cue ball's track survived to the contact, any shot
phase with no stroke, and the time per frame. Without `--calibration` it calibrates
from each clip's first frame with the labels' assumed field of view. The labels format
and how the labels for `clips/m1` were measured are in `tests/data/m1-shots.json`; see
[ADR-0008](doc/adr/0008-m4-robustness-measurement-and-speed-design.md).

```sh
uv run pooltrace replay clips/m1/*.mp4 --labels tests/data/m1-shots.json
# The clips' table, measured again (prints every roll and bounce).
uv run pooltrace measure-table clips/m1/*.mp4 --out m1-table.toml
```

With the physical model it also simulates each labelled shot with the cue ball's
measured speed and reports how far the real cue ball strayed from the predicted path
and where it stopped compared with the prediction.

## Server mode

`pooltrace serve` runs everything above headless and serves it to browsers on the local
network, for example a phone or tablet at the table
([ADR-0011](doc/adr/0011-m7-server-mode-design.md)). It reads the webcam (or `--video`
with a clip, `--loop` to repeat it) and the calibration, clips and profiles in a data
directory, and prints an access token and the page's address:

```sh
uv run pooltrace serve                      # the webcam, files in the current directory
uv run pooltrace serve --video clips/m1/shot3.mp4 --loop --data-dir .
# pooltrace serve: camera 0, data directory /home/you/pool
# access token: 3q2...
#   http://192.168.1.20:8000/?token=3q2...
```

Open that address for the test page: the live video with the balls and the predicted
shot drawn over it; click to aim. Every request needs the token, as `?token=` or as
`Authorization: Bearer`; set your own with `--token` or `POOLTRACE_TOKEN` so a bookmark
keeps working. The API is described at `/docs` (OpenAPI):

- `GET /api/status`, `GET`/`PUT /api/settings` (model, profile, cue elevation, speed
  and spin), `PUT /api/source` (webcam or clip), `PUT`/`DELETE /api/aim`;
- `POST`/`DELETE /api/recording`, `GET /api/clips`, `/api/profiles`,
  `/api/calibrations`;
- step-by-step calibration under `/api/setup/camera` and `/api/setup/table`, and
  `PUT /api/calibration` to switch calibrations;
- `POST /api/jobs/replay` and `/api/jobs/measure-table`, polled at `/api/jobs/{id}`;
- the live state as JSON at `ws://.../ws/state`, in table millimetres with frame
  numbers and capture times; `GET /api/calibration/projection` maps it into the image;
- MJPEG video at `/stream/raw.mjpg` and `/stream/overlay.mjpg` (`width` and `fps`
  query parameters for smaller streams).

Files are named relative to the data directory and cannot point outside it; link a
folder in (for example `clips/`) to use files kept elsewhere. `/api/status` reports the
time per frame and the latency from capture to published state.

## Web app

The browser app in [`web/`](web/) (Svelte 5, Vite, TypeScript) is served by
`pooltrace serve` at `/`
([ADR-0013](doc/adr/0013-m8-web-ui-design.md),
[guide](https://gardeman.github.io/pooltrace/web-app/)). It covers Play (the live view
with the prediction, aiming, speed and spin), Setup (source, camera and table
calibration, profiles), Review (clips, replay, table measurement), Jobs and Status, on a
phone or a laptop. It needs [Node.js](https://nodejs.org/) 22 and
[pnpm](https://pnpm.io/):

```sh
cd web && pnpm install && pnpm build && cd ..
uv run pooltrace serve          # open the printed http://<laptop>:8000/?token=… address
```

## Scope

### Prototype goals (v1)

- Live overlay of the aim line, the first object-ball contact (ghost ball), the cue
  ball's path after contact, the object ball's path, cushion bounces and pocket
  outcomes.
- Runs on one laptop (Apple Silicon Mac) with an existing USB webcam.
- Works with the existing fixed ceiling camera, which is mounted **at an angle**.
- The overlay is shown on the laptop screen, for spectators or a coach.

### Non-goals (for now)

- Spin and speed estimation (v1 predicts directions, not distances).
- Identifying every ball by number, rule enforcement, scoring.
- Mobile app, multi-camera setups.
- Outputs other than the screen overlay (projector, laser, audio are later stages;
  see [ADR-0002](doc/adr/0002-initial-prototype-architecture.md#outputs)).

## Setup and constraints

| Item    | Decision / constraint                                                        |
| ------- | ---------------------------------------------------------------------------- |
| Game    | Pool (8/9-ball), 6 pockets, 57.15 mm balls                                   |
| Table   | 7, 8 or 9 ft; detected automatically (2:1 playfield)                          |
| Camera  | Fixed, ceiling mounted, angled, cannot be moved                              |
| Compute | Apple Silicon Mac; GPU via MPS/Core ML available for detection models        |
| Stack   | Python 3.11+, OpenCV, NumPy; optional YOLO; pooltool for physics v2          |
| Output  | Laptop window: camera view with overlay + top-down mini-map                  |

## How it works

1. **Auto-calibration** (before tracking): detect the table outline, pockets, table
   size and camera pose; the user confirms, or clicks the corners if detection is
   unsure. Saved to a file and re-checked at start-up.
2. **Ball detection and tracking** in table coordinates (mm).
3. **Cue detection**: the cue axis gives the aim direction through the cue ball.
4. **Prediction**: physics simulation along the aim produces a shot prediction
   (paths + events).
5. **Output**: plugins render the shot prediction (v1: screen overlay).

A simple state machine drives it: Idle → Aiming (cue near cue ball) → Shot in
progress (overlay hidden) → Settled (positions refreshed) → Idle.

## Functional requirements

**F1 – Auto-calibration phase** ([ADR-0002](doc/adr/0002-initial-prototype-architecture.md#calibration))

- Camera intrinsics: one-off checkerboard calibration (~5 min), stored per camera.
- Table outline: segment the cloth, fit the 4 cushion lines, intersect for corners,
  confirm the 6 pockets. Produces an image→table homography with no clicking.
- Table size: 2:1 playfield; absolute scale from detected ball size (57.15 mm),
  snapped to the nearest standard size (7 ft ≈ 1980 × 990 mm, 8 ft ≈ 2240 × 1120 mm,
  9 ft ≈ 2540 × 1270 mm).
- Camera pose: `solvePnP` from corners + intrinsics gives height and tilt, used for
  the ball-height correction (ball centres sit 28.6 mm above the cloth).
- Confidence and fallback: show the result for confirmation; fall back to clicking
  corners or pockets when confidence is low.
- Persistence and drift check: save; verify against the live frame on start-up.

**F2 – Ball detection**

- Detect all balls on the playing surface (colour/contour/Hough baseline; YOLO if
  needed).
- Classify at least cue ball vs object balls (v1); solids/stripes/8-ball is a
  stretch goal.
- Temporal tracking (IDs, smoothing) and a "table settled" state.

**F3 – Cue stick detection and aim**

- Detect the cue as a line segment near the cue ball (mask + line fit, Hough lines,
  or a tip/butt keypoint model).
- Aim direction is the cue axis, snapped through the cue ball centre within a
  tolerance.
- Smooth over a few frames; show a "locked" state when the aim is stable.

**F4 – Shot prediction** ([ADR-0002](doc/adr/0002-initial-prototype-architecture.md#physics))

- v1 (geometric): 2D ray cast, ghost-ball contact, object ball along the line of
  centres, cue ball along the tangent line, mirror reflection at cushions, pocket
  detection; up to N events (default 3).
- v2 (physical): pooltool simulation with assumed or user-set speed and tip offset.

**F5 – Screen overlay**

- Paths drawn in table coordinates and warped back to the camera view, plus a
  top-down mini-map.
- Distinct styles for cue ball path, object ball path, contact points and pot/miss.

**F6 – State machine** as described above.

**F7 – Pluggable outputs** ([ADR-0002](doc/adr/0002-initial-prototype-architecture.md#outputs))

| Output             | Stage          | Notes                                                                 |
| ------------------ | -------------- | --------------------------------------------------------------------- |
| Screen overlay     | v1             | Laptop, for spectators/coach                                          |
| Video projector    | v2             | Table→projector homography; vision must mask its own projected lines |
| Laser (ILDA galvo) | v3 experiment  | USB DAC (e.g. Helios); eye safety; class 3B/4 needs an SSM permit     |
| Audio              | Idea           | Tone for aim quality; cues for pot/scratch                            |

## Non-functional targets

| Metric                                   | Target                                             |
| ---------------------------------------- | -------------------------------------------------- |
| Overlay frame rate                       | ≥ 15 fps                                           |
| Latency (camera → overlay)               | < 150 ms                                           |
| Ball position error                      | ≤ 10 mm on the table plane                         |
| Aim angle error                          | ≤ 1°                                               |
| Prediction correctness (v1, no cushion)  | contact ball + direction right in ≥ 90% of shots   |

## Key risks

- **Angled camera:** lower resolution at the far end, perspective error from ball
  height, occlusion by players and other balls.
- **Cue detection** is the hardest part and the most likely source of aim error; a 1°
  error is roughly 4 cm over a 2 m path.
- **Lighting and glare** under the table lamp break simple colour thresholds.
- **Unknown speed and spin:** v1 shows where balls go, not how far.
- **Performance:** detection and physics must fit the frame budget.

## Milestones

1. **M0 – Capture and calibrate:** live feed, auto-calibration with manual fallback,
   top-down warp, saved calibration.
2. **M1 – Balls:** detection and tracking, settled state.
3. **M2 – Physics and overlay with manual aim:** drag the aim with the mouse.
4. **M3 – Cue detection:** replace mouse aim with the detected cue.
5. **M4 – Robustness:** recorded test clips, accuracy measurement, tuning.
6. **M5 – Physical model:** pooltool, speed/spin controls.
7. **M6 – Table profiles:** a table's size, pockets, cushions, cloth and cushion bounce
   in a profile file, measured from recorded clips with `pooltrace measure-table`.
8. **M7 – Server mode:** `pooltrace serve` runs headless and serves a REST API, the
   live state over a WebSocket and MJPEG video on the local network, behind a token.
9. **M8 – Web UI:** a browser app in `web/` of this repo, built only against the M7
   API: Play, Setup, Review, Jobs and Status on a laptop, phone or tablet.

## Open questions

- Camera coverage and resolution: grab a still frame to confirm all 6 pockets are
  visible.
- Record a set of test clips (various shots, lighting) early, so development can
  happen away from the table.

## Documentation

The documentation site is built with [MkDocs Material](https://squidfunk.github.io/mkdocs-material/)
from [`doc/`](doc/) and published from `main` to
<https://gardeman.github.io/pooltrace/>
([ADR-0012](doc/adr/0012-documentation-site-and-community-standards.md)). The CLI and
HTTP API references are generated from the code:

```sh
uv run python scripts/gen_reference.py   # regenerate doc/reference/ after changing commands or routes
uv run mkdocs serve                      # preview the site at http://127.0.0.1:8000
```

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md), the [code of conduct](CODE_OF_CONDUCT.md) and
the [security policy](SECURITY.md). pooltrace is [MIT licensed](LICENSE).

## Decisions

Architecture decisions are recorded as [MADR](https://adr.github.io/madr/) ADRs in
[`doc/adr/`](doc/adr/), managed with the [`adrs`](https://github.com/joshrotenberg/adrs)
CLI.
