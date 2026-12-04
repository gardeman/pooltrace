---
number: 2
title: Python and OpenCV on Apple Silicon
status: accepted
date: 2026-12-04
---

# Python and OpenCV on Apple Silicon

## Context and Problem Statement

The prototype needs live video capture, classic computer vision (segmentation, line
fitting, homographies, pose estimation), possibly a learned detector for balls and
the cue, a 2D physics step and an overlay, all within a ~15 fps frame budget on one
laptop. The available laptop is an Apple Silicon Mac. Which language and core stack
should the prototype use?

## Decision Drivers

* Iteration speed matters most at this stage: most of the work is tuning vision.
* Mature libraries for calibration, homography, `solvePnP` and drawing.
* An easy path to a learned detector (YOLO-type) that can use the Mac's GPU.
* A billiards physics library for the later physical model.

## Considered Options

* Python + OpenCV + NumPy
* Rust (with OpenCV bindings)
* Browser (JS/WASM + TF.js)

## Decision Outcome

Chosen option: "Python + OpenCV + NumPy", because it is the fastest to iterate on,
covers every vision step we need, and gives direct access to PyTorch/Ultralytics
(MPS) and pooltool.

### Consequences

* Good, because OpenCV covers capture, calibration, homography, `solvePnP` and drawing.
* Good, because detection models can run on the Mac GPU through MPS or Core ML.
* Good, because pooltool (Python) is available for the physical model (see ADR-0005).
* Bad, because Python may need care (vectorised NumPy, avoiding copies) to hold the
  frame budget.
* Neutral, because hot paths can later move to native code if profiling demands it.

## Pros and Cons of the Options

### Python + OpenCV + NumPy

* Good, because it has the largest ecosystem for CV prototyping.
* Bad, because it is slower than native code per frame.

### Rust

* Good, because it is fast and safe at runtime.
* Bad, because iteration on vision tuning is slower and ML tooling is thinner.

### Browser

* Good, because it is easy to demo and share.
* Bad, because camera calibration, pose estimation and physics libraries are weaker.
