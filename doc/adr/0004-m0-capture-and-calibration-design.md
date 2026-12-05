---
number: 4
title: M0 capture and calibration design
status: accepted
date: 2026-12-04
links:
- target: 11
  kind: amendedby
---

# M0 capture and calibration design

## Context and Problem Statement

Milestone M0 ("Capture and calibrate", see the [README](../../README.md#milestones))
delivers the live camera feed and the calibration pipeline from
[the initial prototype architecture](0002-initial-prototype-architecture.md#calibration):
camera intrinsics, automatic table outline, table size, camera pose, a manual
fallback, a top-down warp, and a saved calibration that is checked for drift at
start-up.

ADR-0002 fixes the stack (Python, OpenCV, NumPy) and the overall calibration steps.
It leaves open how the code is structured, how the cloth is segmented, which way
round the table lies in the image, how the calibration is stored, how drift is
detected, and how the user drives the steps. The code must also pass the quality gates
from [ADR-0003](0003-static-analysis-and-quality-gates.md) and be testable on machines
without a camera or a table, such as CI and agent worktrees.

## Decision Drivers

* **Testable without hardware:** every algorithm must run on synthetic images rendered
  from a known camera, so accuracy can be measured against ground truth in CI.
* **Robust to lighting and cloth colour:** tables use green, blue or other cloth, and
  the table lamp changes brightness across the cloth.
* **No guessing about orientation:** the angled camera makes the long and short sides
  look alike, and a swapped orientation silently breaks every later milestone.
* **Readable, diffable calibration files** that survive library upgrades.
* **Cheap start-up check** that can run on one frame.
* **Minimal user interaction**, with a manual path when automation is unsure.

## Considered Options

* Code structure
  * Pure calibration core with a thin OpenCV GUI shell
  * One application script per step
* Cloth segmentation
  * Dominant-hue HSV segmentation with cushion-line fitting
  * Fixed green HSV range
  * Learned segmentation model
* Table orientation
  * Choose the orientation with the lowest pose reprojection error
  * Assume the long side runs left to right in the image
* Calibration storage
  * Versioned JSON file
  * OpenCV FileStorage (YAML/XML)
  * NumPy or pickle files
* Drift check
  * Re-detect the outline and compare corner positions
  * Feature matching against a stored reference frame
* Application flow
  * Separate commands for intrinsics, table calibration and the live view
  * One interactive application with modes

## Decision Outcome

Each question has its own chosen option below. Together they give M0 a pure,
testable calibration core behind a thin GUI, stored as versioned JSON.

### Code structure

Chosen option: "Pure calibration core with a thin OpenCV GUI shell", because the core
can then be unit-tested on synthetic frames while only the window and key handling
needs a display.

| Module                   | Responsibility                                                         |
| ------------------------ | ---------------------------------------------------------------------- |
| `pooltrace.table`        | Ball and table constants, standard sizes, size snapping                |
| `pooltrace.intrinsics`   | Checkerboard detection and camera calibration                          |
| `pooltrace.outline`      | Automatic playfield detection with a confidence score                  |
| `pooltrace.pose`         | Homography, `solvePnP` pose, ball-height correction, orientation       |
| `pooltrace.ballsize`     | Cue-ball diameter measurement in the top-down view                     |
| `pooltrace.manual`       | Display-independent corner-click state machine                         |
| `pooltrace.calibration`  | Building, saving, loading and drift-checking a calibration             |
| `pooltrace.warp`         | Top-down warp of a camera frame                                        |
| `pooltrace.capture`      | Frames from a webcam or a video file; recording raw clips and stills   |
| `pooltrace.live`         | Rendering of the live camera view and the top-down view                |
| `pooltrace.cli`          | `pooltrace intrinsics`, `calibrate`, `run` and `record`                |

Automatic and manual calibration produce the same thing, four image corners, and
share one code path from there (`build_calibration`).

Table coordinates are millimetres with the origin at a playfield corner, x along the
long side, y along the short side and z along the table normal.

### Cloth segmentation

Chosen option: "Dominant-hue HSV segmentation with cushion-line fitting", because it
adapts to any cloth colour without training data, and fitting straight lines to the
cushion edges gives sub-pixel corners even when the corners themselves are hidden by
pockets.

1. Find the dominant hue among saturated pixels and keep pixels within a hue band of
   it. The saturation floor is low, because the table lamp washes out the cloth.
2. Clean the mask morphologically and take the largest region.
3. Reduce its convex hull to a quadrilateral, then fit a line to the contour points
   along each side by consensus, so a ragged patch or a pocket does not tilt it.
4. The cushions are covered in the same cloth, so this outline follows their outer
   edge. Move each side in to the bed edge: across the side, find the darkest band
   (the shadowed cushion face, or the rail) and the point inside it where brightness
   is halfway back to the bed level, then fit a line robustly through those points.
5. Intersect neighbouring lines for sub-pixel corners.
6. Score confidence from how well the region fills the quadrilateral and how much of
   the image it covers; below a threshold the user is sent to the manual fallback.

### Table orientation

Chosen option: "Choose the orientation with the lowest pose reprojection error",
because with known intrinsics only the true 2:1 assignment of the corners yields a
consistent camera pose, so the long side is found without any assumption about how the
camera is mounted.

### Calibration storage

Chosen option: "Versioned JSON file", because it is human-readable, diffs cleanly,
needs no extra dependency, and a `schema_version` field lets later milestones migrate
or reject old files explicitly. Intrinsics are stored in their own file per camera,
because they outlive table calibrations.

### Drift check

Chosen option: "Re-detect the outline and compare corner positions", because it reuses
the calibration detector, needs no stored image, and reports the shift in pixels. The
result is `ok`, `drifted` (any corner moved more than a threshold, default 8 px) or
`unknown` (the outline could not be detected, for example because a player blocks the
view), and the user is asked to recalibrate unless it is `ok`.

### Application flow

Chosen option: "Separate commands for intrinsics, table calibration and the live view",
because the three steps happen at very different frequencies (once per camera, once
per table set-up, every session), each command stays small, and each writes a file the
next one reads, so any step can be redone on its own.

* `pooltrace intrinsics`: grab checkerboard views from the webcam (or read a folder of
  images) and save the intrinsics.
* `pooltrace calibrate`: detect the table automatically, show the outline for
  confirmation or switch to clicking the four corners, measure the cue ball to snap the
  table size (or let the user pick 7, 8 or 9 ft), and save the calibration.
* `pooltrace run`: load the calibration, run the drift check, then show the live
  camera view with the outline and a top-down window. `--video` plays a recorded clip
  instead of the webcam, so the live view can be tested and developed without the
  table; `--record` also saves the raw frames.
* `pooltrace record`: save a raw clip from the webcam at the calibrated image size,
  with `s` saving lossless stills next to it, so clips and test frames can be
  collected at the table for development away from it.

### Consequences

* Good, because every algorithm is covered by tests with ground truth from synthetic
  renders, in CI and without hardware.
* Good, because a wrong orientation, a moved camera and a failed detection are all
  detected rather than silently producing wrong coordinates.
* Bad, because synthetic renders are cleaner than real frames (no glare, players or
  pockets), so real-world accuracy is only established when the pipeline runs at the
  table.
* Bad, because the GUI shell has no automated tests; it is kept thin for that reason.
* Neutral, because the bed edge seen from an angle lies a little inside the cushion
  nose, which overhangs it; the offset is not yet measured and is refined in M4.
* Neutral, because confirming the six pockets from ADR-0002 is deferred to M4; M0
  derives the pocket positions from the corners.

### Confirmation

* Unit tests on synthetic renders check the accuracy targets: intrinsics within 2%,
  corners within 3 px, camera height within 2% and tilt within 1°, ball-height
  correction within 2 mm, and size snapping for each standard table.
* A calibration file round-trips without loss, and the drift check accepts an
  unchanged frame and rejects a shifted one.
* Real frames from the table are kept in `tests/data/` with hand-labelled corners;
  outline detection must find them within 10 px.
* Real-world accuracy is confirmed by running `pooltrace calibrate` and `pooltrace run`
  at the table.

## Pros and Cons of the Options

### Code structure

#### Pure calibration core with a thin OpenCV GUI shell

* Good, because the core is testable without a display or camera.
* Good, because later milestones reuse the core directly.
* Bad, because there are more modules to navigate.

#### One application script per step

* Good, because each step is easy to read on its own.
* Bad, because logic and GUI code mix, so little can be tested automatically.

### Cloth segmentation

#### Dominant-hue HSV segmentation with cushion-line fitting

* Good, because it adapts to the cloth colour and lighting.
* Good, because line fitting is sub-pixel and tolerant of pockets at the corners.
* Bad, because a large object of a similar colour can confuse it.

#### Fixed green HSV range

* Good, because it is the simplest option.
* Bad, because it breaks on blue or worn cloth and under coloured light.

#### Learned segmentation model

* Good, because it is the most robust to clutter.
* Bad, because it needs labelled data that we do not have yet.

### Table orientation

#### Choose the orientation with the lowest pose reprojection error

* Good, because it needs no assumption about the camera mounting.
* Bad, because it depends on reasonable intrinsics.

#### Assume the long side runs left to right in the image

* Good, because it is trivial.
* Bad, because it is silently wrong for some camera placements.

### Calibration storage

#### Versioned JSON file

* Good, because it is readable, diffable and dependency-free.
* Bad, because matrices are stored as nested lists.

#### OpenCV FileStorage (YAML/XML)

* Good, because OpenCV reads and writes matrices natively.
* Bad, because the format is OpenCV-specific and awkward to validate.

#### NumPy or pickle files

* Good, because they are compact and exact.
* Bad, because they are binary, and pickle can execute code when loaded.

### Drift check

#### Re-detect the outline and compare corner positions

* Good, because it reuses the detector and reports the shift in pixels.
* Bad, because it cannot decide while the table is heavily occluded.

#### Feature matching against a stored reference frame

* Good, because it works with partial occlusion.
* Bad, because the moving balls and players create false matches, and a reference
  image must be stored.

### Application flow

#### Separate commands for intrinsics, table calibration and the live view

* Good, because each step can be repeated on its own, and its output is a file.
* Good, because the commands are small and easy to script.
* Bad, because the user has to run them in the right order the first time.

#### One interactive application with modes

* Good, because a first-time user is guided through every step.
* Bad, because it is a larger GUI state machine, which is the part we cannot test.
* Bad, because redoing one step means going through the application's menus.

## More Information

* Task breakdown for M0: dependencies and test set-up; table constants and size
  snapping; intrinsics; outline detection; pose and ball-height correction; ball-size
  measurement; manual corner picker; calibration build, storage and drift check;
  top-down warp; webcam capture and CLI.
* Verified at the table by the user: live capture from the USB webcam on the Apple
  Silicon Mac, and calibration accuracy with the real angled ceiling camera.
