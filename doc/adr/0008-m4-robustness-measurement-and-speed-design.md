---
number: 8
title: M4 robustness, measurement and speed design
status: accepted
date: 2026-12-05
---

# M4 robustness, measurement and speed design

## Context and Problem Statement

Milestone M4 ("Robustness: recorded test clips, accuracy measurement, tuning", see the
[README](../../README.md#milestones)) turns the known limits of M1–M3 into measured,
improved behaviour:

* There is no repeatable way to score the whole pipeline on recorded shots. The M2 and
  M3 checks were one-off scripts, and measuring where a fast cue ball went from its
  detections failed: at 29 fps it is blurred and often not detected.
* The cue's elevation is assumed ([ADR-0007](0007-m3-cue-detection-and-aim-design.md)),
  which leaves an aim error of about 1–3° on this camera. The cue casts a clear shadow
  on the cloth.
* A struck cue ball is often lost: the M3 tracker kept its ID from the stroke to the
  first contact in 5 of the 7 labelled shots in `clips/m1`.
* A false "shot in progress" starts when a player lifts the cue across the balls
  (`shot1.mp4` at 19.1 s). Hidden balls' tracks, coasting at rest, take over detections
  up to 25 cm away: another ball reappearing, or false detections along the cue.
* Ball detection takes 130–300 ms per 1080p frame, two thirds of it in per-pixel
  masks and the cloth estimate over the whole table, so the live view runs at a few
  frames per second against a 15 fps target. Between two frames only about 1% of the
  table changes (median over the clips; 5% at the 90th percentile).

The camera's real intrinsics are not available yet, so everything is measured with
the assumed 70° field of view used by the M1–M3 tests.

## Decision Drivers

* **Measured, not asserted:** every improvement is scored on the recorded clips with
  labels that do not come from the component being scored.
* **Aim error ≤ 1°, 15 fps** and **contact ball and direction right in ≥ 90% of shots**
  (README targets).
* **No regression:** M1 accuracy (10 mm, no missed or extra balls) and the M3 cue
  tests still hold.
* **Testable without hardware:** synthetic renders for each mechanism, clips for the
  whole.

## Considered Options

* Measuring the pipeline
  * A replay command scoring clips against per-shot labels
  * Tests that replay the clips in the test suite
* Shot labels
  * Motion streaks from frame differencing, checked by eye
  * The ball detector's detections
* Cue elevation
  * Where the cue's shadow meets the cue's axis on the cloth
  * Triangulating the cue with calibrated lamp positions
  * The assumed elevation of ADR-0007
* Fast balls
  * Motion streaks for moving tracks, against the settled table
  * Elongated (blurred) ball templates in the detector
* Hidden balls
  * Re-acquire a hidden resting ball only where it was
  * Confirm a shot only after two frames of movement
* Frame rate
  * Re-detect only what changed, with a cached cloth estimate
  * Full detection every few frames
  * A coarser ball-plane view

## Decision Outcome

Each question has its own chosen option below.

| Module               | Responsibility                                                       |
| -------------------- | -------------------------------------------------------------------- |
| `pooltrace.replay`   | Replaying a clip through the pipeline and scoring shots against labels |
| `pooltrace.motion`   | The change map and motion streaks against a background view           |
| `pooltrace.balls`    | Detection, now incremental over changed regions                       |
| `pooltrace.tracking` | Tracks, now fed by streaks and with a re-acquisition gate             |
| `pooltrace.cue`      | The cue, now with its shadow and a measured elevation                 |

### Measuring the pipeline

Chosen option: "A replay command scoring clips against per-shot labels", because
clips stay outside git (they are tens of megabytes each) and new clips recorded at the
table should be scored the same way without changing code.

`pooltrace replay CLIP --labels LABELS` runs the live pipeline frame by frame
(detection, tracking, cue, shot phases, prediction and drawing, without windows) and
reports, per labelled shot: when the shot phase started against the stroke, the
predicted first object ball against the labelled one, the cue's aim (the last steady aim
before the stroke) against the cue ball's travel direction, and the predicted
object-ball direction against the labelled one. It also lists shot phases with no
stroke, and the time per frame. Without a calibration file it calibrates from the
clip's first frame with an assumed field of view, like the tests.

### Shot labels

Chosen option: "Motion streaks from frame differencing, checked by eye", because the
detector misses exactly the fast, blurred balls whose directions matter, and labels
must not come from the component being scored.

Each frame after the stroke is differenced against a frame just before it; a moving
ball shows as a streak blob whose centroid is its mid-exposure position. A line fit
through the cue ball's streaks before its first contact gives its travel direction; the
same for the object ball after contact. Picks are checked on overlays, and what cannot
be measured is left out of the labels with a note. The labels for `clips/m1` are
committed as `tests/data/m1-shots.json`.

### Cue elevation

Chosen option: "Where the cue's shadow meets the cue's axis on the cloth", because the
shadow of a straight line on a plane passes through the point where the line meets
that plane, whatever the light. The cue's axis, extended past the tip, meets the
cloth R / tan(e) beyond the cue ball centre (e being the elevation); the shadow line,
measured exactly on the cloth plane, must pass through that point. This fixes e from
one frame, with no lamp calibration and for any number of lamps (each shadow gives the
same answer).

The shadow is found as a thin dark band beside the shaft (darker than the local cloth,
with the cloth's colour), and the elevation is solved along with the aim. When the
shadow runs almost along the cue (the point is then poorly fixed), lies off the cloth,
or is not found, the assumed elevation of ADR-0007 is used.

### Fast balls

Chosen option: "Motion streaks for moving tracks, against the settled table", because
the differencing that labels fast balls also finds them live, and only tracks that are
already moving need it.

A background view is kept from the last settled frame. For a track that is moving
(above 200 mm/s) and has no detection, a streak blob near its prediction (a ball-wide
blob, not a thin cue or a large arm, and not at a ball's settled spot, which shows the
vacated cloth) is used as its measurement.

### Hidden balls

Chosen option: "Re-acquire a hidden resting ball only where it was", because a ball
cannot move while hidden and at rest, so a far detection belongs to something else.

A track that is at rest and was not seen in the last frame matches detections within
two ball radii of its position only; a moving or just-seen track keeps the speed-based
gate (a struck ball can jump 20 cm in a frame). As a second guard, the shot phase
ignores a "moved" ball that sits on another ball's settled spot (an ID swap).

### Frame rate

Chosen option: "Re-detect only what changed, with a cached cloth estimate", because
only about 1% of the table changes between frames, and re-detecting the unchanged
rest repeats work whose result is already known.

Each frame's ball-plane view is compared with the previous one in 64 mm tiles. Masks
are computed only in the changed tiles (plus a margin) and are unknown elsewhere; balls
outside them are kept and treated as known. The cloth estimate is cached and refreshed
by a full detection at least once a second and whenever more than a quarter of the
table changes. The detection steps themselves are unchanged.

### Consequences

* Good, because every claim about the pipeline is now a number from `pooltrace replay`
  on labelled clips, and new clips only need a labels file.
* Good, because the elevation is measured where the shadow allows, with the same
  fallback as before where it does not.
* Good, because detection time follows what happens on the table.
* Bad, because a ball that creeps slower than the change threshold is updated only by
  the periodic full detection (at least once a second).
* Bad, because streak measurements are less precise than detections (the centroid of a
  blur), which is enough to keep a track but not for 10 mm positions.
* Bad, because the labels for `clips/m1` cover eight shots, several of them without an
  object-ball direction, which is little data for the README's 90% target.
* Neutral, because the assumed field of view still applies to every real-clip number
  until the camera is calibrated.

### Confirmation

* `pooltrace replay` on all five clips with `tests/data/m1-shots.json`, before and after
  the changes: shot timing, false shots, aim error, first contact and frame time.
* Synthetic renders: a cue with a shadow at known elevations, a motion-blurred rolling
  ball, hidden balls next to a moving cue, and incremental detection against full
  detection on the same frames.
* The M1–M3 tests (synthetic scenes, labelled stills, cue stills) still pass.

## Pros and Cons of the Options

### Measuring the pipeline

#### A replay command scoring clips against per-shot labels

* Good, because it works on any clip with a labels file, including new ones.
* Bad, because the clips are not in git, so CI cannot run it.

#### Tests that replay the clips in the test suite

* Good, because regressions would fail the build.
* Bad, because the clips would have to be committed, and a full replay takes minutes.

### Shot labels

#### Motion streaks from frame differencing, checked by eye

* Good, because it sees blurred balls and is independent of the detector and tracker.
* Bad, because the arm and cue also move, so picks need checking by eye.

#### The ball detector's detections

* Good, because they are already computed.
* Bad, because they miss fast balls and would score the detector with itself.

### Cue elevation

#### Where the cue's shadow meets the cue's axis on the cloth

* Good, because it needs no lamp model and works with several lamps.
* Bad, because it is poorly conditioned when the shadow runs along the cue, and the
  shadow must be found next to a bright shaft and a hand.

#### Triangulating the cue with calibrated lamp positions

* Good, because it would also use the shadow's direction.
* Bad, because it needs the lamps' positions, measured from soft ball shadows.

#### The assumed elevation of ADR-0007

* Good, because it is simple and already built.
* Bad, because it leaves 1–3° of aim error on this camera.

### Fast balls

#### Motion streaks for moving tracks, against the settled table

* Good, because it uses information the detector throws away, at little cost.
* Bad, because a streak is a coarse position.

#### Elongated (blurred) ball templates in the detector

* Good, because it would give a precise position.
* Bad, because the template depends on the unknown speed and direction, multiplying
  the fitting work.

### Hidden balls

#### Re-acquire a hidden resting ball only where it was

* Good, because it removes the cause (wrong associations), not a symptom.
* Bad, because a ball moved by hand while hidden gets a new track.

#### Confirm a shot only after two frames of movement

* Good, because it is a small change to the shot phases.
* Bad, because wrong associations persist for several frames, and it delays real shots.

### Frame rate

#### Re-detect only what changed, with a cached cloth estimate

* Good, because the result for unchanged regions is the same and the cost follows the
  action on the table.
* Bad, because it adds state to detection.

#### Full detection every few frames

* Good, because it is simple.
* Bad, because in the frames between, new and moved balls are not seen.

#### A coarser ball-plane view

* Good, because every step gets cheaper.
* Bad, because the worst real-still error is already 9 mm against the 10 mm target.

## More Information

* The shadow principle: if a line meets a plane at point G, every shadow of the line on
  that plane (from any light) is a line through G, since G is its own shadow.
* Baselines measured before the changes are in the pull request.
