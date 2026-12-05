# Getting started

## Install

pooltrace needs [uv](https://docs.astral.sh/uv/) and Python 3.13, which uv installs for
you. The physics engine, [pooltool](https://github.com/ekiefl/pooltool), does not support
Python 3.14 yet.

```sh
git clone https://github.com/gardeman/pooltrace.git
cd pooltrace
uv sync
uv run pooltrace --help
```

The first start after installing waits about 20 s while the physics compiles; later
starts take under a second.

## 1. Calibrate the camera (once per camera)

Print [`checkerboard-9x6-25mm.pdf`](checkerboard-9x6-25mm.pdf) at 100% on A4, mount it
flat and hold it in front of the webcam. Space grabs a view; enter calibrates after five
or more views.

```sh
uv run pooltrace intrinsics --pattern 9x6 --square-mm 25
```

This writes `intrinsics.json`. See [ADR-0004](adr/0004-m0-capture-and-calibration-design.md).

## 2. Calibrate the table

Put the cue ball on the table. pooltrace finds the playfield outline; confirm it with
enter, or press `m` and click the four corners. Then confirm the table size (7, 8 or
9 ft), which is estimated from the cue ball.

```sh
uv run pooltrace calibrate
```

This writes `calibration.json`. At every start, pooltrace checks that the camera has not
moved since.

## 3. Run

```sh
uv run pooltrace run
```

The camera view shows the outline and every ball (numbered, the cue ball ringed in
white) and a top-down view, and says whether the table has settled. Aim with the cue, or
drag the mouse, and the predicted shot is drawn. `q` quits. See [Usage](usage.md) for the
controls.

Use `--camera N` before the command for another webcam (`uv run pooltrace --camera 1 run`),
and `--video clip.mp4` to play a recorded clip instead of the webcam.

!!! tip "Use a phone or tablet"
    `uv run pooltrace serve` runs the same pipeline headless and serves it to a browser on
    the local network. See [Server mode](server.md).
