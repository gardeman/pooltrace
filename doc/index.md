# pooltrace

Live shot prediction for pool. A webcam watches the table; pooltrace detects the balls
and the cue stick, predicts what happens if the player shoots along the current aim, and
draws the predicted paths, collisions, cushion bounces and pocket outcomes over the video
in real time.

![The live view while a player aims: every ball ringed and numbered, the cue's line locked on the cue ball, the predicted paths and where each ball stops, and the top-down view inset](images/live-view.jpg)

The player is lining up a shot. pooltrace has found every ball (magenta rings, the cue
ball in white) and the cue (yellow line, "locked" once the aim is steady). It simulates
the shot with a physics engine: the cue ball's path in white to the ghost ball where it
meets ball 11, ball 11's path in cyan off the bottom cushion, and a ring where each ball
comes to rest. The line at the bottom names the ball hit, how sure the prediction is and
the shot settings.

![The same shot as an animation: the aim, then the stroke, after which the prediction is hidden until the balls have settled](images/aim-and-shot.gif)

## What it does

- **Calibrates itself** from a fixed, angled ceiling camera: the table outline, size and
  camera pose, with a manual fallback.
- **Tracks the balls** in table millimetres and knows when the table has settled.
- **Reads the cue** to get the aim, or lets you aim with the mouse or the API.
- **Simulates the shot** with [pooltool](https://github.com/ekiefl/pooltool): speed, spin,
  throw, cushions, pockets and where every ball stops, on a measured
  [table profile](usage.md#table-profiles).
- **Scores itself** on recorded clips with `pooltrace replay`.
- **Serves a browser app** on the local network with `pooltrace serve`: a REST API, the
  live state over a WebSocket and MJPEG video.

## Where to go next

- [Getting started](getting-started.md): install, calibrate the camera and the table, run.
- [Usage](usage.md): aiming, shot settings, recording, replay and table profiles.
- [Server mode](server.md): `pooltrace serve`, the live state and the video streams.
- [CLI reference](reference/cli.md) and [HTTP API reference](reference/http-api.md),
  generated from the code.
- [Architecture decisions](decisions.md): why pooltrace is built the way it is.

pooltrace is a prototype, developed in milestones (see the
[README](https://github.com/gardeman/pooltrace#milestones)), and
[MIT licensed](https://github.com/gardeman/pooltrace/blob/main/LICENSE).
