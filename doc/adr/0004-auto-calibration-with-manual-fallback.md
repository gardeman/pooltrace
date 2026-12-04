---
number: 4
title: Auto-calibration with manual fallback
status: accepted
date: 2026-12-04
---

# Auto-calibration with manual fallback

## Context and Problem Statement

Before tracking can start, the system needs the table outline, pocket positions,
table size and camera pose (see ADR-0003). The table size is not known up front, and
the setup should not require tape measures or careful clicking. How is calibration
done?

## Decision Drivers

* Minimal manual work for the user.
* Robust to lighting and to someone standing in the view.
* Detect when the camera has moved since the last calibration.

## Considered Options

* Automatic calibration phase, with user confirmation and a manual fallback
* Manual calibration only (click corners, type table size)

## Decision Outcome

Chosen option: "Automatic calibration phase, with user confirmation and a manual
fallback". It runs before tracking:

1. **Camera intrinsics (one-off, manual):** checkerboard calibration (~5 min), stored
   per camera.
2. **Table outline:** segment the cloth, fit the 4 cushion lines, intersect for the
   corners, confirm the 6 pockets as dark notches.
3. **Table size:** the playfield is 2:1; absolute scale comes from detected ball size
   (57.15 mm), snapped to the nearest standard size (7, 8 or 9 ft).
4. **Camera pose:** `solvePnP` from corners + intrinsics gives height and tilt.
5. **Confidence:** show the detected outline and size for confirmation; if confidence
   is low, fall back to clicking the corners or pockets.
6. **Persistence:** save the calibration; verify it against the live frame on start-up
   and re-run if it no longer matches.

### Consequences

* Good, because normal use needs no measuring or clicking.
* Good, because a moved camera is detected instead of silently producing bad paths.
* Bad, because cloth segmentation and line fitting add code and tuning compared with
  clicking corners.
* Neutral, because the checkerboard step remains manual, but only once per camera.

## Pros and Cons of the Options

### Manual calibration only

* Good, because it is simple and predictable to implement.
* Bad, because it requires measuring the table and re-clicking whenever the camera
  moves.
