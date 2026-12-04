---
number: 3
title: Fixed angled camera with table-plane homography
status: accepted
date: 2026-12-04
---

# Fixed angled camera with table-plane homography

## Context and Problem Statement

The webcam is mounted in the ceiling, but at an angle, and cannot be moved. Ball
positions, aim lines and predicted paths must be expressed in real table coordinates
(mm) for physics to be correct, and drawn back onto the angled camera image. How do we
map between the image and the table?

## Decision Drivers

* The camera position is a fixed constraint.
* Physics needs metric, top-down coordinates.
* Ball centres sit 28.6 mm above the cloth, which an angled view shifts visibly.
* The mapping must be cheap enough to apply every frame.

## Considered Options

* Homography to the table plane, with camera pose for ball-height correction
* Homography to the cloth plane only
* Full 3D tracking of the table every frame

## Decision Outcome

Chosen option: "Homography to the table plane, with camera pose for ball-height
correction", because the camera is fixed, so the mapping can be computed once, and the
pose (from `solvePnP`) lets us project ball centres onto the plane at ball-centre
height instead of the cloth plane.

All internal state (balls, aim, predicted paths) lives in top-down table coordinates
(mm). Rendering warps back to the camera view.

### Consequences

* Good, because physics and detection logic work in a simple 2D metric space.
* Good, because the mapping is a single matrix multiply per point at runtime.
* Bad, because the far end of the table has lower resolution and more occlusion.
* Bad, because it needs camera intrinsics (see ADR-0004) for the pose and the
  ball-height correction.
* Neutral, because if the camera is bumped, the calibration must be re-run.

## Pros and Cons of the Options

### Homography to the cloth plane only

* Good, because it needs no intrinsics.
* Bad, because ball centres are systematically offset, worst at the far end.

### Full 3D tracking every frame

* Good, because it would also handle a moving camera.
* Bad, because it is unnecessary for a fixed camera and costs frame budget.
