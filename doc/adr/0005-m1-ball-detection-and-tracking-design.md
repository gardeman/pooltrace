---
number: 5
title: M1 ball detection and tracking design
status: accepted
date: 2026-12-04
---

# M1 ball detection and tracking design

## Context and Problem Statement

Milestone M1 ("Balls", see the [README](../../README.md#milestones) and requirement F2)
finds every ball on the playfield from the calibrated camera of
[ADR-0004](0004-m0-capture-and-calibration-design.md), tells the cue ball from the
object balls, tracks balls over time with stable IDs and smoothing, and reports when
the table has settled. Positions are table millimetres and must be within 10 mm.

[The initial architecture](0002-initial-prototype-architecture.md) suggests a colour,
contour or Hough baseline with YOLO in reserve. It leaves open where in the pipeline
balls are found, how, how the cue ball is recognised, how detections become tracks,
what "settled" means, and what the algorithms are tested on.

Frames from the real table (`clips/m1/`) show what that has to survive: the table
lamp washes out the middle of the cloth, every ball casts a dark contact shadow,
balls touch in clusters, solids and stripes share colours with the cloth (dark green)
or with each other, and players' hands and the cue lie on the cloth.

## Decision Drivers

* **10 mm in table coordinates** for every ball, including touching balls and balls
  against a cushion, from an angled camera whose view of a ball depends on where it is.
* **No training data yet:** there are two labelled real frames and some short clips.
* **Testable without hardware**, as in ADR-0004: synthetic renders with ground truth,
  plus a few labelled real frames.
* **No false balls** from hands, the cue, pockets or shadows; a false ball would be
  tracked and predicted against.
* **Fast enough to run live**; the overall 15 fps target belongs to M4.

## Considered Options

* Where to detect
  * In a view of the plane through the ball centres
  * In the camera image
  * In the cloth-plane top-down view from M0
* How to detect
  * Cloth-difference masks and fitting each ball's expected outline
  * Hough circle transform
  * Difference from a reference frame of the empty table
  * Learned detector (YOLO)
* Cue ball
  * The whitest ball, if white enough
  * Colour histogram classifier per ball
* Tracking
  * Nearest-neighbour association with a constant-velocity alpha-beta filter
  * Kalman filters with optimal (Hungarian) assignment
  * No tracking: per-frame detections only
* Settled state
  * No tracked ball moves more than a threshold over a hold time
  * Speed of every track below a threshold
  * Pixel difference between frames
* Test data
  * Synthetic renders with cushions and shadows, plus hand-labelled real stills
  * Synthetic renders only
  * Real clips and labels committed to the repository

## Decision Outcome

Each question has its own chosen option below. Together they detect balls by fitting
the outline each ball must have at its position, which keeps the centre unbiased by
shadows and neighbours, and track them with a light filter that is cheap enough to run
every frame.

### Where to detect

Chosen option: "In a view of the plane through the ball centres", because there a
ball's centre lands exactly on its table position and the ball's outline is an ellipse
whose shape follows from the calibration alone, so the detector knows what to look for
everywhere on the table.

The camera frame is warped onto the plane one ball radius above the cloth at
0.5 px/mm. Seen along rays at angle t from the vertical, a ball's outline on that plane
is an ellipse with semi-axes R and R / cos(t), stretched away from the point below the
camera; its centre is the ball centre to within half a millimetre.

### How to detect

Chosen option: "Cloth-difference masks and fitting each ball's expected outline",
because it needs no training data and fitting the full expected outline gives sub-pixel
centres that are not pulled by shadows, neighbours or the cushion.

| Module               | Responsibility                                                   |
| -------------------- | ---------------------------------------------------------------- |
| `pooltrace.balls`    | Ball-plane view, masks, outline fitting, cue-ball classification |
| `pooltrace.tracking` | Tracks with stable IDs, smoothing and the settled state          |
| `pooltrace.live`     | Drawing balls, IDs, the cue ball and the settled state           |

1. **Cloth estimate:** a weighted Gaussian blur over the bed pixels that have the cloth's
   chromaticity gives the local cloth colour, so the lamp's fall-off does not matter
   and large objects (a sleeve, a hand) never become "cloth". Shadows keep the cloth's
   chromaticity and count; pixels past the bed edge do not.
2. **Two masks:** the *strict* mask marks pixels whose chromaticity differs from the
   cloth, or that are much brighter or darker. Shadows keep the cloth's chromaticity,
   so they stay out of it, but so do the mid-tones of dark balls. The *generous* mask
   adds Lab colour and brightness differences, which fills dark balls but includes some
   shadow.
3. **Candidates:** peaks of the generous mask's distance transform.
4. **Fit:** each candidate is moved (sub-pixel) to where its expected ellipse best
   covers ball pixels while a ring just outside it is cloth. The ring is scored with the
   strict mask on the camera side, where the shadow falls, so the shadow counts as
   cloth instead of pulling the centre towards the camera. Past the bed edge the view
   shows the cushion face, which is scored with the strict mask too, and parts of the
   table the camera does not see are unknown.
5. **Accept:** candidates with at least 80% of the ellipse covered and 65% of the ring
   cloth are accepted best first. Accepted balls then count as known, neither ball nor
   cloth, so a touching neighbour does not spoil a ball's ring; balls hidden in a blob
   with their neighbours are found from what the known balls leave unexplained. Balls
   cannot overlap, and a centre is at least 0.6 R from the bed edge.
6. **Refit and validate:** every ball is refitted with all other balls known, and while
   any ball has less than 72% of its ring cloth, the worst is dropped and the rest are
   re-scored. A candidate on an arm can pass acceptance only while its neighbours on
   the arm hide its ring, so it fails once they are dropped.
7. **Explained blobs:** near each ball, the strict mask must be covered by the outlines
   of accepted balls, apart from half a ball's area; a ball touching a hand, an arm or
   the cue is dropped, while a thin line along a cushion does not count.

### Cue ball

Chosen option: "The whitest ball, if white enough", because the cue ball is the only
ball that is white all over: the whitest ball is the cue ball when at least 85% of its
inner ellipse is white (low saturation, bright). Striped balls seen from above show at
most about 78% white in the real frames.

### Tracking

Chosen option: "Nearest-neighbour association with a constant-velocity alpha-beta
filter", because at most sixteen balls and a ball's speed bound make greedy matching
against the predicted positions unambiguous, and an alpha-beta filter both smooths
resting balls and follows rolling ones without a full covariance model.

* Each track predicts its position from its velocity; detections are matched to the
  nearest prediction, closest pairs first, within a gate that grows with the track's
  speed.
* Matched tracks are corrected with smoothing gains, except that a young track uses
  the least-squares start-up gains (its second detection sets the velocity) and a
  large residual (a collision, a cushion, a ball stopping) uses high gains for that
  frame.
* Unmatched detections start new tracks, which are reported once seen in several
  frames; tracks missing for a few frames are coasted, then dropped (a pocketed ball,
  or one hidden by a player).
* A track is the cue ball when most of its detections were.

### Settled state

Chosen option: "No tracked ball moves more than a threshold over a hold time", because
displacement over a window is insensitive to per-frame noise and needs no velocity
estimate. The table is settled when, over the last 0.5 s, no track has appeared or
disappeared and every track has drifted less than 5 mm (the mean of the window's
first third against the mean of its last third) and strayed less than 10 mm from
its median. Comparing means rather than single positions tolerates the few
millimetres of jitter of a resting ball.

### Test data

Chosen option: "Synthetic renders with cushions and shadows, plus hand-labelled real
stills", because renders give exact ground truth for every table size and camera
placement, and real stills catch what renders miss.

* The synthetic renderer draws balls with their true perspective outline, solid and
  striped styles, a highlight and a contact shadow, and optionally cloth-covered
  cushions with the shaded undercut beneath the nose.
* Real stills are committed under `tests/data/` as JPEGs with ball centres labelled by
  a method independent of the detector: eyeballed points refined by a constrained
  Hough circle fit in the camera image, each checked by eye.
* Clips stay out of git (`clips/` is ignored); measurements on them are run by hand and
  reported in pull requests.

### Consequences

* Good, because the centre estimate uses the whole outline the ball must have, so
  shadows, touching neighbours and cushions bias it by millimetres, not centimetres.
* Good, because hands, the cue and pockets are rejected by shape, without a separate
  classifier.
* Good, because everything is testable in CI on synthetic renders and committed stills.
* Bad, because detection takes about 130–300 ms per 1080p frame in Python, below the
  15 fps target; speeding it up (cropping around tracks, fewer passes) is left to M4.
* Bad, because the real stills' calibration uses an assumed focal length (a 70°
  field of view, no lens distortion), since the camera's own intrinsics are not in the
  repository; labels and detections go through the same calibration, so the measured
  error is unaffected, but absolute positions on the real table are only as good as that
  assumption until real intrinsics are used.
* Bad, because a full triangle rack hides the interior balls' outlines; M1 is measured
  on open and clustered layouts, and the rack is left to M4.
* Neutral, because only the cue ball is classified; solids, stripes and the 8-ball are a
  stretch goal not attempted in M1.

### Confirmation

* Synthetic renders for 7, 8 and 9 ft tables and three camera placements, with a
  touching triangle, a touching pair, a ball on every cushion and the rest scattered:
  every ball is found, nothing else is, and every position is within 10 mm.
* Labelled real stills: every labelled ball is found, nothing else on the playfield
  (including a hand and the cue), positions within 10 mm, and the cue ball identified.
* Tracking and the settled state on synthetic sequences: stable IDs through motion,
  unsettled while balls roll, settled after they stop; and on the real shot clips by
  hand, as described in the pull request.

## Pros and Cons of the Options

### Where to detect

#### In a view of the plane through the ball centres

* Good, because centres map straight to table positions.
* Good, because the expected outline of a ball is known everywhere.
* Bad, because shadows on the cloth shift towards the camera in this view and must be
  handled.

#### In the camera image

* Good, because no warp is needed and the outline is a near-circle.
* Bad, because its size and the height correction vary across the image, and every
  detection still has to be mapped through the pose.

#### In the cloth-plane top-down view from M0

* Good, because it already exists.
* Bad, because ball centres are 28.6 mm above the cloth, so every position is displaced
  away from the camera by up to two centimetres and the outline is not centred on it.

### How to detect

#### Cloth-difference masks and fitting each ball's expected outline

* Good, because it adapts to cloth colour and lamp fall-off and needs no training.
* Good, because a full-outline fit is precise and resists shadows and clusters.
* Bad, because it is slower than a single-pass blob detector.

#### Hough circle transform

* Good, because it is a standard, fast baseline.
* Bad, because shadows, stripes and highlights create competing edges, and touching
  balls give spurious circles.

#### Difference from a reference frame of the empty table

* Good, because it cleanly separates anything on the cloth.
* Bad, because the table is rarely empty, the lamp and players change the lighting, and
  shadows and hands differ from the reference as much as balls do.

#### Learned detector (YOLO)

* Good, because it could also classify every ball.
* Bad, because there is no labelled training set yet, and its boxes would still need a
  precise centre fit for 10 mm.

### Cue ball

#### The whitest ball, if white enough

* Good, because it is simple and measured on real frames.
* Bad, because a stripe lying with its band hidden could look all white.

#### Colour histogram classifier per ball

* Good, because it extends to identifying every ball.
* Bad, because it needs labelled examples per ball under this lamp.

### Tracking

#### Nearest-neighbour association with a constant-velocity alpha-beta filter

* Good, because it is small, fast and enough for sixteen balls.
* Bad, because two balls passing very close at speed could swap IDs.

#### Kalman filters with optimal (Hungarian) assignment

* Good, because it is optimal under its noise model.
* Bad, because it needs tuned noise models and an extra dependency (SciPy) for the
  assignment, with no measured benefit at this scale.

#### No tracking: per-frame detections only

* Good, because it is simplest.
* Bad, because IDs, smoothing and the settled state all need history.

### Settled state

#### No tracked ball moves more than a threshold over a hold time

* Good, because it is robust to noise and clear to explain.
* Bad, because it reports settling only after the hold time.

#### Speed of every track below a threshold

* Good, because it reacts immediately.
* Bad, because velocity estimates are noisy for resting balls.

#### Pixel difference between frames

* Good, because it needs no tracking.
* Bad, because players moving around the table look like motion.

### Test data

#### Synthetic renders with cushions and shadows, plus hand-labelled real stills

* Good, because it combines exact ground truth with real-world checks.
* Bad, because labelling real stills is manual and only as precise as the labeller,
  a few millimetres.

#### Synthetic renders only

* Good, because it is fully automatic.
* Bad, because M0 showed that renders miss what breaks on the real table.

#### Real clips and labels committed to the repository

* Good, because tests would cover motion on real footage.
* Bad, because clips are tens of megabytes each and would bloat every clone; the
  large-file check refuses them.

## More Information

* Builds on [ADR-0004](0004-m0-capture-and-calibration-design.md) (calibration, pose and
  ball-height correction) and [ADR-0002](0002-initial-prototype-architecture.md).
* Quality gates: [ADR-0003](0003-static-analysis-and-quality-gates.md).
