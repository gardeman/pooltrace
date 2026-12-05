# Server mode

`pooltrace serve` runs the whole pipeline headless and serves it to browsers on the
local network, for example a phone or tablet at the table
([ADR-0011](adr/0011-m7-server-mode-design.md)). A browser app (milestone M8) and any
other client use only this API.

## Start it

```sh
uv run pooltrace serve                       # the webcam, files in the current directory
uv run pooltrace serve --video clips/m1/shot3.mp4 --loop --data-dir .
```

```text
pooltrace serve: camera 0, data directory /home/you/pool
access token: 3q2...
  http://192.168.1.20:8000/?token=3q2...
  http://127.0.0.1:8000/?token=3q2...
API schema: http://127.0.0.1:8000/docs?token=3q2...
```

Open one of the addresses for the [web app](web-app.md), once it is built
(`cd web && pnpm install && pnpm build`), with Play, Setup, Review, Jobs and Status.
Without a build, the address shows a simple test page: the live video with the balls and
the predicted shot drawn over it, where a click aims and a right-click clears the aim.

## Access

Every request, WebSocket and video stream needs the access token, as
`Authorization: Bearer <token>` or as `?token=<token>` (browsers cannot add headers to
images or WebSockets). Without it, requests get `401` and WebSockets are closed with
code `1008`. Set your own token with `--token` or `POOLTRACE_TOKEN`, so a bookmark keeps
working.

The server listens on all interfaces (`--host`, default `0.0.0.0`) over plain HTTP:
anyone who can watch the network traffic can read the token. Use it on networks you
trust.

## The data directory

`--data-dir` (default: the current directory) holds `clips/`, `profiles/`,
`intrinsics.json` and `calibration.json`. Every file in a request is named relative to
it, and paths that point outside it are refused. Link a folder in (for example
`clips/`) to use files kept elsewhere.

## Live state

`ws://<host>:8000/ws/state?token=<token>` sends one JSON message per processed frame:

```json
{
  "frame": 1234,
  "captured": 1796500000.123,
  "published": 1796500000.160,
  "latency_ms": 37.2,
  "calibrated": true,
  "phase": "idle",
  "settled": true,
  "balls": [{"id": 3, "position_mm": [654.0, 933.6], "velocity_mm_s": [0.0, 0.0],
             "cue": true, "visible": true}],
  "cue_aim": {"direction": [0.5646, -0.8254], "locked": true, "elevation_deg": 10.0},
  "aim_point_mm": null,
  "summary": "cue aim, locked: hits 11 (100%) [1.50 m/s, centre]",
  "prediction": {"aim": [0.5646, -0.8254], "object_ball": 11, "ghost_mm": [1210.3, 125.0],
                 "paths": [{"ball": 3, "cue": true, "points_mm": [[654.0, 933.6]]}],
                 "events": [{"kind": "contact", "ball": 3, "position_mm": [1210.3, 125.0],
                             "other": 11, "confidence": 1.0}],
                 "dimmed": false}
}
```

Positions are in top-down **table millimetres**, from the corner at pocket 0, with x
along the table. To draw them over the video, apply the homography from
[`GET /api/calibration/projection`](reference/http-api.md#get-api-calibration-projection),
which maps table millimetres at ball-centre height to camera pixels. A top-down view
needs no video at all.

## Video

| Stream | Content |
| --- | --- |
| `/stream/raw.mjpg` | the camera image |
| `/stream/overlay.mjpg` | the image with the balls and the prediction drawn, as `pooltrace run` shows it |

Both are MJPEG, which a browser shows in an `<img>` tag. `width` scales the frames down
and `fps` limits the rate, for example `?width=960&fps=10` for a phone. Frames are
encoded only while someone is watching.

## Control and setup

Everything the commands do is available over REST; the
[HTTP API reference](reference/http-api.md) lists every route. In short:

- `GET /api/status`: source, calibration, settings, recording and timing.
- `PUT /api/settings`: model, table profile, cue elevation, speed and spin.
- `PUT /api/source`: a webcam or a clip from the data directory.
- `PUT`/`DELETE /api/aim`: the manual aim, in table millimetres.
- `POST`/`DELETE /api/recording`: record raw frames to a clip.
- `GET /api/clips`, `/api/profiles`, `/api/calibrations`: what is in the data directory.
- `/api/setup/camera` and `/api/setup/table`: calibration, step by step.
- `POST /api/jobs/replay` and `/api/jobs/measure-table`: background jobs, polled at
  `/api/jobs/{id}` for progress and the report.

## Performance

`/api/status` reports the median and 95th-percentile time per frame and the latency from
frame capture to published state. On the 1080p test clips, with a client on the state
stream and one on the overlay video, the median is 33–42 ms per frame. The latency to a
phone also depends on the network.
