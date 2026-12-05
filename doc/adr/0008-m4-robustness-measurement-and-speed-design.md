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
| `pooltrace.tracking` | Tracks, now fed by streaks, with a re-acquisition gate and priority   |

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

Chosen option: "The assumed elevation of ADR-0007", because measuring the elevation
from the cue's shadow was built and evaluated, and it made the aim worse, not better.

The shadow method rests on a sound principle: the shadow of a straight line on a plane
passes through the point where the line meets that plane, whatever the light. The cue's
axis, extended past the tip, meets the cloth R / tan(e) beyond the cue ball centre (e
being the elevation), so the shadow line, measured on the cloth plane, fixes e with no
lamp calibration. In practice it is badly conditioned. With lamps above the table the
shadow diverges from the cue by only about k · tan(e) (k being the lamp's sideways
offset per unit height), which is 0.3–7° on synthetic renders and under 4° in most
frames of the clips, so e depends on a one- or two-millimetre offset extrapolated some 160 mm past the
ball. Measured:

* Synthetic cues with a known light: elevation errors up to 7.4° (median 2.7°) where a
  solution was found, and no solution in 4 of 24 cases.
* The labelled real shots: no solution in four of eight shots (the hand's shadow or
  nothing was found), estimates jumping between 1° and 14° within half a second of
  aiming, and a larger aim error than the fixed 10° in 12 of the 17 frames where it
  found an elevation.

The elevation each real shot implies (from the cue line and the labelled travel) ranges
from 6.6° to 16.9°, steeper with a rail bridge, so no single learned value reaches the
1° target either: the median of the other shots would bring the mean error over the
eight shots from 1.38° to 0.96°, but learning within a session (each clip) would make
two of its three later shots worse. The elevation stays an assumption, set with
`--cue-elevation`, and measuring it is left for a second camera view or a calibrated
lamp model.

### Fast balls

Chosen option: "Motion streaks for moving tracks, against the settled table", because
the differencing that labels fast balls also finds them live.

A background view is kept from the last settled frame. Streaks are ball-wide blobs
against it (not a thin cue or a large arm, and not at a ball's settled spot, which
shows the vacated cloth). A ball blurred over more than 1.4 diameters is often fitted
twice by the detector, once near each end of its streak: two or more detections on one
streak become a single ball at the streak's centroid (one detection is left alone, as
the streak may be the cue moving behind a ball). A track moving faster than 200 mm/s
without a detection may take a streak near its prediction. Tracks that are already
established are matched before new ones, so a duplicate detection cannot start a
track that takes the ball over; on the clips this, more than the streaks, keeps the
struck cue ball's track.

### Hidden balls

Chosen option: "Re-acquire a hidden resting ball only where it was", because a ball
cannot move while hidden and at rest, so a far detection belongs to something else.

A track that is at rest and was not seen in the last frame matches detections within
two ball radii of its position only; a moving or just-seen track keeps the speed-based
gate (a struck ball can jump 20 cm in a frame), and so does the cue ball for two unseen
frames, because the cue tip often hides it just before the stroke. As a second guard, the shot phase
ignores a "moved" ball that sits on another ball's settled spot (an ID swap).

### Frame rate

Chosen option: "Re-detect only what changed, with a cached cloth estimate", because
only about 1% of the table changes between frames, and re-detecting the unchanged
rest repeats work whose result is already known.

Each frame's ball-plane view is compared with the previous one in 64 mm tiles. Masks
are computed only in the changed tiles (plus a margin) and are unknown elsewhere; balls
outside them are kept and treated as known. The cloth estimate is cached and refreshed
by a full detection at least every 30 frames and whenever more than a quarter of the
table changes. The detection steps themselves are unchanged; known balls are applied as
a mask within each fit's window instead of copying the score layers, and candidate
search, streaks and the cue-ball test work on bounding boxes.

### Consequences

* Good, because every claim about the pipeline is now a number from `pooltrace replay`
  on labelled clips, and new clips only need a labels file.
* Bad, because the cue's elevation is still assumed, so the aim error stays about
  1–3° on this camera (1.1–1.4° mean on the clips' shots).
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
* Synthetic renders: a motion-blurred rolling ball, hidden balls and duplicate
  detections, and incremental detection against full detection on the same frames.
* The shadow-elevation evaluation on synthetic cues and the labelled shots (results in
  the pull request).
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
* Bad, because it is badly conditioned when the shadow runs almost along the cue, which
  it does with lamps above the table; measured, it was worse than the assumed
  elevation on synthetic and real shots.

#### Triangulating the cue with calibrated lamp positions

* Good, because a known lamp turns the shadow's small divergence into an elevation.
* Bad, because it needs the lamps' positions, measured from soft ball shadows, and is
  conditioned by the same small divergence.

#### The assumed elevation of ADR-0007

* Good, because it is simple, already built and, measured, better than the shadow.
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
