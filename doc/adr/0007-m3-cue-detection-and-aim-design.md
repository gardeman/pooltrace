---
number: 7
title: M3 cue detection and aim design
status: accepted
date: 2026-12-05
---

# M3 cue detection and aim design

## Context and Problem Statement

Milestone M3 ("Cue detection", see the [README](../../README.md#milestones), F3 and F6)
replaces the mouse aim of [M2](0006-m2-shot-prediction-and-manual-aim-design.md) with
the cue the player is holding: find the cue near the cue ball, turn it into an aim
direction in table coordinates, smooth it, show when it is locked, and drive the README's
state machine (Idle → Aiming → Shot in progress → Settled).

The real clips (`clips/m1/`) show what the camera sees while a player aims. The shaft
is a pale line, 10–15 px wide, with its tip a few centimetres behind the cue ball. Often
only 10–20 cm of it is visible between the bridge hand and the ball, and the rest runs
under the arm or off the table. The cue also casts a clear shadow on the cloth.

The cue is not on the table: its butt is raised, typically 5–15° above horizontal.
From a single camera, a line in the image fixes only the plane through the camera
centre that contains the cue. The cue's direction within that plane, and with it the
horizontal aim, depends on the cue's elevation. On this table the camera hangs about
1.5 m above the cloth, beside a long rail, tilted about 30°. Each degree of elevation
error moves the aim by 0.25–0.9° on the clips' shots, and by up to about 1.2° for a
ball on the far side of the table.

## Decision Drivers

* **Aim error ≤ 1°** (README target); a 1° error is about 4 cm over 2 m.
* **What the camera sees:** a short, thin, pale shaft next to a hand, pointing at a
  known cue ball.
* **No training data**, as for M1.
* **Cheap:** it runs next to ball detection (130–300 ms per frame).
* **Testable without hardware:** synthetic renders with a known cue, plus real stills.
* **M2 stays:** the physics, the overlay and the shot-prediction value do not change
  ([ADR-0006](0006-m2-shot-prediction-and-manual-aim-design.md#output-interface)).

## Considered Options

* Finding the cue
  * A thin bright line pointing at the cue ball, searched around it
  * Hough line transform over the frame
  * Learned keypoint detector (tip and butt)
* From the image line to the aim
  * The cue's camera plane, through the cue ball centre at an assumed elevation
  * Mapping the line onto the ball plane
  * Triangulating the cue with its shadow
* Smoothing and lock
  * Median of recent aims, locked when they agree
  * Alpha-beta filter on the aim angle
* Aim source
  * The cue while it is at the cue ball, the mouse otherwise
  * Only the cue
* When the overlay is shown
  * From the last settled positions, until a ball that is seen moves
  * Only while the tracker says settled

## Decision Outcome

Each question has its own chosen option below. Together they find the cue where it
must be (pointing at the cue ball), use the camera geometry exactly, and make the one
unknown, the cue's elevation, an explicit setting with a measured error.

| Module            | Responsibility                                                     |
| ----------------- | ------------------------------------------------------------------ |
| `pooltrace.cue`   | Finding the shaft, the aim from it, smoothing and the locked state |
| `pooltrace.shot`  | The state machine: settled snapshot, aiming, shot in progress      |
| `pooltrace.aim`   | The manual aim, now the fallback                                   |
| `pooltrace.live`  | Drawing the cue line, the locked state and the shot state          |

### Finding the cue

Chosen option: "A thin bright line pointing at the cue ball, searched around it",
because the cue must point at the cue ball to be an aim. Searching only the lines
through the ball makes the search one-dimensional and cheap, and ignores pale objects
elsewhere: diamonds, cue racks, a cue lying on the table.

1. **Ridge image:** a white top-hat of the grey image (square kernel), in a window
   around the cue ball, keeps bright structures narrower than about two shaft widths. A shaft
   survives; the hand, the arm and the cloth's lamp glare mostly do not.
2. **Radial search:** for every direction from the cue ball (1° steps, refined in 0.25°
   steps around the best), a strip along the ray from just outside the ball to about
   16 ball radii is scored. A sample counts
   as shaft where the strip's centre is brighter in the ridge image than both of its
   sides, so a blob wider than the strip (a hand) does not count. The best direction is
   the one with the largest share of shaft samples.
3. **Centreline fit:** across the strip, the ridge's centroid gives a sub-pixel centre
   point every pixel along the shaft; a robust line fit (Huber) through them gives the
   cue line.
4. **Accept:** at least 35% of the strip and 40 samples are shaft, the shaft starts
   within 6 ball radii of the ball centre (the tip is at the ball), and the line passes
   within 0.6 ball radii of the ball centre (the cue points at the ball; side spin aims
   off centre by less than that).

### From the image line to the aim

Chosen option: "The cue's camera plane, through the cue ball centre at an assumed
elevation", because it uses the calibrated camera exactly and leaves a single, named
unknown.

The image line and the camera centre span a plane that contains the cue. The cue is
taken to pass through the cue ball centre, one ball radius above the cloth, descending
towards the ball at the elevation angle; of the two such directions in the plane, the
one with the shaft behind the ball is the aim. The elevation defaults to 10° and is
set with `pooltrace run --cue-elevation DEG`.

The default comes from the three shots in the clips whose cue-ball direction could be
measured. The detected cue matches the ball's travel at elevations of about 8°, 11° and
13°. With the default, the expected aim error is about 1–3° on this camera, which is
outside the target. It is reported as a limit (see Consequences) rather than hidden.

### Smoothing and lock

Chosen option: "Median of recent aims, locked when they agree", because a median
ignores a single bad frame (a finger crossing the shaft) without a motion model, and
the aim of a player who is lining up a shot does not move smoothly anyway.

The aim is the median angle of the detections in the last 0.5 s. The aim is *locked*
when at least three detections in that window lie within 0.5° of the median. The
overlay draws the prediction in full colour only while the aim is locked, and dimmed
otherwise.

### Aim source

Chosen option: "The cue while it is at the cue ball, the mouse otherwise", because the
mouse stays useful for planning, for a clip without a visible cue, and when the camera
cannot see the cue (the cue ball against the near rail, the shaft under the arm).

### When the overlay is shown

Chosen option: "From the last settled positions, until a ball that is seen moves",
because a player aiming leans over the table and hides balls, which makes the M1
tracker read "moving" ([ADR-0005](0005-m1-ball-detection-and-tracking-design.md)), so
the M2 rule hid the overlay exactly while it was needed.

* **Settled:** the tracker says settled; the ball positions are stored as the snapshot.
* **Aiming:** a cue is found at the snapshot's cue ball; the prediction uses the
  snapshot and the cue's aim.
* **Shot in progress:** a ball that is seen is more than 20 mm from its snapshot
  position, or the cue ball has not been seen for three frames in a row (a struck cue
  ball is blurred and often lost); the overlay is hidden until the tracker says
  settled again.
* **Idle:** settled, no cue at the cue ball; the mouse aim applies.

### Consequences

* Good, because the cue is found with a few milliseconds of work, without training
  data, and only where it could be an aim.
* Good, because the geometry is exact for a known elevation, so the remaining error has
  a single cause that can be set, measured and later removed.
* Good, because the overlay stays up while the player leans over the table.
* Bad, because the assumed elevation leaves an aim error of about 1–3° on this camera,
  more for balls on the far side and for steep (jump or masse) cues, outside the 1°
  target.
* Bad, because a cue ball against the near rail shows little or no shaft to the camera,
  and a shaft that is mostly hidden by the arm can be missed; the mouse aim remains.
* Bad, because the elevation default rests on three shots and on the clips' assumed
  focal length; it should be re-measured with the real intrinsics.
* Neutral, because measuring the elevation from the cue's shadow (below) could remove
  most of the error, at the cost of calibrating the table lamps.

### Confirmation

* Synthetic renders with a drawn cue (a tapered cylinder with a ferrule, a bridge hand,
  at several positions, directions and elevations): the aim is recovered to within a
  few tenths of a degree when the assumed elevation is right, and the error from a
  wrong elevation matches the geometry.
* No cue is reported for a table without a cue, a cue pointing elsewhere, or a hand
  alone.
* Labelled real aiming stills: the detected line matches the shaft.
* Unit tests of smoothing, locking and the state machine.

## Pros and Cons of the Options

### Finding the cue

#### A thin bright line pointing at the cue ball, searched around it

* Good, because the search is one-dimensional, cheap, and uses the strongest
  constraint there is.
* Bad, because a cue that does not point at the cue ball's centre within the tolerance
  is not found, which is fine for an aim but not for other uses of the cue.

#### Hough line transform over the frame

* Good, because it is standard and finds any straight line.
* Bad, because the table edges, rails, diamonds and the cue rack give many strong
  lines, and a short shaft next to a hand gives a weak one.

#### Learned keypoint detector (tip and butt)

* Good, because it can learn the cue's look, including partial views.
* Bad, because there is no labelled data, and sub-degree precision needs many labels.

### From the image line to the aim

#### The cue's camera plane, through the cue ball centre at an assumed elevation

* Good, because it is exact for the right elevation and has one parameter.
* Bad, because the elevation is assumed.

#### Mapping the line onto the ball plane

* Good, because it reuses the M1 ball-plane view.
* Bad, because it is the same as assuming a level cue (0°), which is wrong by 8–14° on
  the clips, so the aim would be off by several degrees.

#### Triangulating the cue with its shadow

* Good, because the shadow is a second view of the cue from a known plane (the cloth),
  so the elevation could be measured on every frame.
* Bad, because it needs the table lamps' positions (several lamps give several
  shadows), and soft shadow edges have to be measured to a few millimetres; there is
  no clean data for that yet.

### Smoothing and lock

#### Median of recent aims, locked when they agree

* Good, because it is robust to single bad frames and needs no motion model.
* Bad, because it lags by up to half the window when the player turns the cue.

#### Alpha-beta filter on the aim angle

* Good, because it is the same filter as the ball tracks.
* Bad, because one bad frame pulls it, and its velocity term models a motion that
  aiming does not have.

### Aim source

#### The cue while it is at the cue ball, the mouse otherwise

* Good, because the cue wins whenever it is there, and the mouse still works when it
  is not.
* Bad, because two sources can confuse; the overlay says which one is in use.

#### Only the cue

* Good, because it is the simplest to explain.
* Bad, because shots the camera cannot see would get no prediction at all.

### When the overlay is shown

#### From the last settled positions, until a ball that is seen moves

* Good, because hidden balls and false "moving" from an arm no longer hide the overlay,
  and a real shot still does.
* Bad, because a ball that is moved while hidden is noticed only once it is seen again.

#### Only while the tracker says settled

* Good, because it is the M2 rule, already built.
* Bad, because the overlay disappears whenever the player leans over the table.

## More Information

* Elevation sensitivity on this camera: a cue at elevation e seen in the image is
  consistent with any elevation; assuming e' instead turns the aim by roughly
  (|B − N| / H) · (tan e − tan e') radians across the line from the camera's nadir N to
  the ball B, with H the camera height above the ball centres.
* The shadow method is the natural next step once the real camera is calibrated and
  clean single shots are recorded (README milestone M4, robustness).
