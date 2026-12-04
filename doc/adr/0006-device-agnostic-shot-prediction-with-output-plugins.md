---
number: 6
title: Device-agnostic shot prediction with output plugins
status: accepted
date: 2026-12-04
---

# Device-agnostic shot prediction with output plugins

## Context and Problem Statement

v1 shows the prediction as an overlay on the laptop screen, but other outputs are
likely later: a video projector over the table, a laser (ILDA galvo) projector, or
audio cues for the shooter. How should the prediction be handed to whatever presents
it?

## Decision Drivers

* Adding an output must not require changes to vision or physics code.
* Several outputs may run at once (e.g. screen + projector).
* Each output has its own coordinate system and limits (pixels, projector space,
  laser point budget, sound).

## Considered Options

* A device-agnostic shot prediction consumed by output plugins
* Draw directly onto the camera frame in the prediction code

## Decision Outcome

Chosen option: "A device-agnostic shot prediction consumed by output plugins".

The predictor emits a **shot prediction**: paths in table coordinates (mm) and an
ordered list of events (contact, cushion, pocket, miss), each with a position and a
confidence. Output plugins subscribe to it and render it in their own way.

| Output             | Stage          | Notes                                                                 |
| ------------------ | -------------- | --------------------------------------------------------------------- |
| Screen overlay     | v1             | Camera view + top-down mini-map, for spectators/coach                 |
| Video projector    | v2             | Table→projector homography; vision must mask its own projected lines |
| Laser (ILDA galvo) | v3 experiment  | USB DAC (e.g. Helios); few paths; eye safety; class 3B/4 needs an SSM permit in Sweden |
| Audio              | Idea           | Tone for aim quality; short cues for pot/scratch                      |

Only the screen overlay is in scope for v1.

### Consequences

* Good, because new outputs are additive.
* Good, because the shot prediction is easy to log and replay for testing.
* Bad, because it adds a small abstraction layer before there is a second output.
* Neutral, because projector and laser outputs need their own calibration
  (table→device mapping).

## Pros and Cons of the Options

### Draw directly onto the camera frame

* Good, because it is the least code for v1.
* Bad, because every new output would require changes deep in the pipeline.
