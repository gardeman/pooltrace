---
number: 2
title: Initial prototype architecture
status: accepted
date: 2026-12-04
---

# Initial prototype architecture

## Context and Problem Statement

The prototype watches a pool table through a webcam, tracks the balls and the cue,
predicts the shot and presents the prediction. The webcam is mounted in the ceiling at
an angle and cannot be moved. Everything must run within a ~15 fps frame budget on one
Apple Silicon Mac. Shot speed and spin cannot be observed before the shot, and the
table size is not known up front.

Before building, we need to settle five related questions:

1. Which language and core stack should the prototype use?
2. How do we map between the angled camera image and the table?
3. How is calibration done?
4. Which physics model predicts the shot?
5. How is the prediction handed to whatever presents it?

## Decision Drivers

* **Stack:** iteration speed matters most at this stage, because most of the work is
  tuning vision. We need mature libraries for calibration, homography, `solvePnP` and
  drawing, an easy path to a learned (YOLO-type) detector that can use the Mac's GPU,
  and a billiards physics library for the later physical model.
* **Mapping:** the camera position is fixed. Physics needs metric, top-down
  coordinates. Ball centres sit 28.6 mm above the cloth, which shifts them visibly in
  an angled view. The mapping must be cheap enough to apply every frame.
* **Calibration:** minimal manual work for the user. It must cope with changes in
  lighting and with someone standing in the view, and it must detect when the camera
  has moved since the last calibration.
* **Physics:** speed and spin are unknown in v1. The prediction must run every frame
  within the frame budget, and its errors should be easy to reason about while tuning
  the vision pipeline. We need a path to realistic physics later.
* **Outputs:** adding an output must not require changes to vision or physics code.
  Several outputs may run at once (e.g. screen + projector), and each has its own
  coordinate system and limits (pixels, projector space, laser point budget, sound).

## Considered Options

* **Stack**
  * Python + OpenCV + NumPy
  * Rust (with OpenCV bindings)
  * Browser (JS/WASM + TF.js)
* **Mapping**
  * Homography to the table plane, with camera pose for ball-height correction
  * Homography to the cloth plane only
  * Full 3D tracking of the table every frame
* **Calibration**
  * Automatic calibration phase, with user confirmation and a manual fallback
  * Manual calibration only (click corners, type table size)
* **Physics**
  * 2D geometric model in v1, pooltool in a later version
  * pooltool from the start
  * A custom physics engine with friction and spin
* **Outputs**
  * A device-agnostic shot prediction consumed by output plugins
  * Draw directly onto the camera frame in the prediction code

## Decision Outcome

### Stack

Chosen option: "Python + OpenCV + NumPy", because it is the fastest to iterate on,
covers every vision step we need, and gives direct access to PyTorch/Ultralytics (MPS)
and pooltool.

### Mapping

Chosen option: "Homography to the table plane, with camera pose for ball-height
correction", because the camera is fixed, so the mapping can be computed once, and the
pose (from `solvePnP`) lets us project ball centres onto the plane at ball-centre
height instead of the cloth plane.

All internal state (balls, aim, predicted paths) lives in top-down table coordinates
(mm). Rendering warps back to the camera view.

### Calibration

Chosen option: "Automatic calibration phase, with user confirmation and a manual
fallback", because normal use needs no measuring or clicking, while low-confidence
detections can still be corrected by hand. It runs before tracking:

1. **Camera intrinsics (one-off, manual):** checkerboard calibration (~5 min), stored
   per camera.
2. **Table outline:** segment the cloth, fit the 4 cushion lines, intersect them to
   get the corners, and confirm the 6 pockets as dark notches.
3. **Table size:** the playfield is 2:1; absolute scale comes from detected ball size
   (57.15 mm), snapped to the nearest standard size (7, 8 or 9 ft).
4. **Camera pose:** `solvePnP` from corners + intrinsics gives height and tilt.
5. **Confidence:** show the detected outline and size for confirmation; if confidence
   is low, fall back to clicking the corners or pockets.
6. **Persistence:** save the calibration; verify it against the live frame on start-up
   and re-run if it no longer matches.

### Physics

Chosen option: "2D geometric model in v1, pooltool in a later version", because speed
and spin cannot be observed in v1, and a geometric model is cheap, deterministic and
keeps vision errors separate from physics errors.

v1: ray cast from the cue ball along the aim, ghost-ball contact point, object ball
leaves along the line of centres, cue ball along the tangent line (stun shot), mirror
reflection at cushions, pocket detection by intersection with pocket mouths, up to N
events (default 3).

Later (milestone M5): [pooltool](https://github.com/ekiefl/pooltool) with assumed or
user-set speed and tip offset.

### Outputs

Chosen option: "A device-agnostic shot prediction consumed by output plugins", because
new outputs can then be added without touching vision or physics code, and several can
run at once.

The predictor emits a **shot prediction**: paths in table coordinates (mm) and an
ordered list of events (contact, cushion, pocket, miss), each with a position and a
confidence. Output plugins subscribe to it and render it in their own way.

| Output             | Stage         | Notes                                                                                  |
| ------------------ | ------------- | -------------------------------------------------------------------------------------- |
| Screen overlay     | v1            | Camera view + top-down mini-map, for spectators/coach                                  |
| Video projector    | v2            | Table→projector homography; vision must mask its own projected lines                   |
| Laser (ILDA galvo) | v3 experiment | USB DAC (e.g. Helios); few paths; eye safety; class 3B/4 needs an SSM permit in Sweden |
| Audio              | Idea          | Tone for aim quality; short cues for pot/scratch                                       |

Only the screen overlay is in scope for v1.

### Consequences

* Good, because OpenCV covers capture, calibration, homography, `solvePnP` and drawing,
  and detection models can run on the Mac GPU through MPS or Core ML.
* Good, because physics and detection logic work in a simple 2D metric space, and the
  mapping costs a single matrix multiply per point at runtime.
* Good, because normal use needs no measuring or clicking, and a moved camera is
  detected instead of silently producing bad paths.
* Good, because the v1 physics is cheap, deterministic and easy to verify against real
  shots, and it isolates vision errors from physics-model errors.
* Good, because new outputs are additive, and the shot prediction is easy to log and
  replay for testing.
* Bad, because Python may need care (vectorised NumPy, avoiding copies) to hold the
  frame budget.
* Bad, because the far end of the table has lower resolution and more occlusion.
* Bad, because cloth segmentation and line fitting add code and tuning compared with
  clicking corners.
* Bad, because v1 shows directions, not distances, and ignores throw, spin and cushion
  compression.
* Bad, because the output plugin layer is an abstraction added before there is a
  second output.
* Neutral, because hot paths can later move to native code if profiling demands it.
* Neutral, because the checkerboard step remains manual, but only once per camera, and
  calibration must be re-run if the camera is bumped.
* Neutral, because the shot-prediction interface is the same for the geometric model
  and pooltool.
* Neutral, because projector and laser outputs need their own calibration
  (table→device mapping).

## Pros and Cons of the Options

### Stack

#### Python + OpenCV + NumPy

* Good, because it has the largest ecosystem for CV prototyping.
* Bad, because it is slower than native code per frame.

#### Rust (with OpenCV bindings)

* Good, because it is fast and safe at runtime.
* Bad, because iterating on vision tuning is slower and ML tooling is thinner.

#### Browser (JS/WASM + TF.js)

* Good, because it is easy to demo and share.
* Bad, because camera calibration, pose estimation and physics libraries are weaker.

### Mapping

#### Homography to the table plane, with camera pose for ball-height correction

* Good, because it gives metric, top-down coordinates at the cost of one matrix
  multiply per point.
* Good, because the camera pose corrects the offset of ball centres above the cloth.
* Bad, because it needs camera intrinsics.

#### Homography to the cloth plane only

* Good, because it needs no intrinsics.
* Bad, because ball centres are systematically offset, worst at the far end.

#### Full 3D tracking of the table every frame

* Good, because it would also handle a moving camera.
* Bad, because it is unnecessary for a fixed camera and costs frame budget.

### Calibration

#### Automatic calibration phase, with user confirmation and a manual fallback

* Good, because it needs no measuring or clicking in normal use.
* Good, because it detects when the camera has moved.
* Bad, because cloth segmentation and line fitting need more code and tuning.

#### Manual calibration only (click corners, type table size)

* Good, because it is simple and predictable to implement.
* Bad, because it requires measuring the table and re-clicking whenever the camera
  moves.

### Physics

#### 2D geometric model in v1, pooltool in a later version

* Good, because it needs no speed or spin inputs and runs well within the frame budget.
* Good, because it keeps an upgrade path to realistic physics.
* Bad, because v1 ignores throw, spin and cushion compression.

#### pooltool from the start

* Good, because it is realistic and maintained.
* Bad, because it needs speed and spin inputs we cannot observe yet, and adds
  dependency weight early.

#### A custom physics engine with friction and spin

* Good, because it can be tailored to our needs.
* Bad, because it reinvents what pooltool already does well.

### Outputs

#### A device-agnostic shot prediction consumed by output plugins

* Good, because outputs are additive and can run side by side.
* Good, because each output handles its own coordinate system and limits.
* Bad, because it adds an abstraction layer before there is a second output.

#### Draw directly onto the camera frame in the prediction code

* Good, because it is the least code for v1.
* Bad, because every new output would require changes deep in the pipeline.
