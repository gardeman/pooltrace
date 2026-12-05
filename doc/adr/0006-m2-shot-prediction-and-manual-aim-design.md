---
number: 6
title: M2 shot prediction and manual aim design
status: accepted
date: 2026-12-05
---

# M2 shot prediction and manual aim design

## Context and Problem Statement

Milestone M2 ("Physics and overlay with manual aim", see the
[README](../../README.md#milestones) and requirements F4–F6) predicts what happens when
the cue ball is shot along an aim the user drags with the mouse, and draws the
prediction over the live view. Cue detection (M3) will later replace the mouse.

[The initial architecture](0002-initial-prototype-architecture.md#physics) already
settles the model: a 2D geometric ray cast with ghost-ball contact, the object ball
along the line of centres, the cue ball along the tangent line, mirror reflections at
cushions, pockets by intersection with pocket mouths, and up to N events. It also
settles that the predictor emits a device-agnostic shot prediction for output plugins.
It leaves open how pockets are modelled, where a prediction ends, what happens when a
ball in motion meets another ball, what an event's confidence means, how the user
aims, when the overlay is shown, and how much of the plugin layer to build now.

The balls come from [the M1 tracker](0005-m1-ball-detection-and-tracking-design.md):
track IDs, table millimetres, one track flagged as the cue ball, and a settled state.

## Decision Drivers

* **Directions, not distances:** v1 has no speed or spin, so a prediction says where
  balls go, not how far ([ADR-0002](0002-initial-prototype-architecture.md#physics)).
* **Aim error ≤ 1°** and **contact ball and direction right in ≥ 90% of shots** (README
  targets): the overlay should say when a small aim error would change the outcome.
* **Cheap:** it runs every frame next to detection, which already takes most of the
  frame budget.
* **Testable without hardware:** exact geometry is easy to test on constructed shots;
  the real clips give a few shots to compare against.
* **Replaceable aim:** M3 must be able to swap the mouse for the detected cue without
  touching the physics or the overlay.

## Considered Options

* Pockets
  * Openings in the cushion lines
  * Capture circles at the pocket centres
  * Full pocket jaw geometry
* Where a path ends
  * At a pocket, another ball, or after a number of cushions
  * After a fixed travelled distance
* A ball in motion meeting another ball
  * End the path with a contact event
  * Chain the collisions
* Confidence
  * Agreement across aims within ±1°
  * A fixed decay per event
  * No confidence
* Manual aim
  * Drag the aim point in either view, with keys for fine turns
  * Drag an angle around the cue ball
  * Keyboard only
* When the overlay is shown
  * Only while the table is settled
  * Always, from the current tracks
* Output interface
  * A shot-prediction value drawn by the screen overlay
  * A plugin registry now

## Decision Outcome

Each question has its own chosen option below. Together they give a small, exact
ray caster whose output is a plain value, so the aim source and the outputs can change
independently.

| Module              | Responsibility                                                      |
| ------------------- | ------------------------------------------------------------------- |
| `pooltrace.physics` | Pockets, ray casting, contacts, reflections, the shot prediction    |
| `pooltrace.aim`     | The manual aim and the prediction for a table state                 |
| `pooltrace.overlay` | Drawing a shot prediction on the camera view and the top-down view  |
| `pooltrace.live`    | Composing the live views, now with the prediction                   |

All geometry works on ball centres in table millimetres. A moving centre reflects off
the cushion lines one ball radius inside the playfield edge, and meets another ball
when the centres are one diameter apart (the ghost ball). At contact the object ball
leaves along the line of centres and the cue ball along the tangent line (a stun shot);
after a full-ball hit the cue ball stops where it made contact.

### Pockets

Chosen option: "Openings in the cushion lines", because a pocket is exactly where a
cushion line has no cushion, so one test at each cushion hit decides between a
reflection and a pot.

The playfield corners are where the cushion noses would meet. A corner pocket opens
each of its two cushion lines for 82 mm from the corner (a 116 mm mouth across the
noses), a side pocket opens its cushion line for 64.5 mm either side of the middle
(a 129 mm mouth); both are inside the WPA ranges. A ball whose centre reaches a
cushion line inside an opening is potted. Jaws, rattles and pocket shelves are not
modelled, so a ball that only just reaches an opening counts as potted.

### Where a path ends

Chosen option: "At a pocket, another ball, or after a number of cushions", because
without speed any distance would be invented, while the number of events matches
[ADR-0002](0002-initial-prototype-architecture.md#physics) ("up to N events,
default 3").

Each path (the cue ball's, the object ball's) ends at a pocket, at a contact with
another ball, or at its third cushion. A cue ball that reaches its third cushion
without touching a ball ends with a *miss* event.

### A ball in motion meeting another ball

Chosen option: "End the path with a contact event", because a second collision depends
on speeds and spin that v1 does not know, so a chained path would look more certain
than it is.

Only the cue ball's first contact sends a second ball on its way; any later contact
(the object ball or the cue ball reaching another ball) ends that path with a contact
event. Balls other than the cue ball and the first object ball stay where they are.

### Confidence

Chosen option: "Agreement across aims within ±1°", because ±1° is the aim error the
system targets, so an event that survives it is one the user can rely on, and one that
does not (a thin cut, a ball near a pocket jaw) is shown as uncertain.

The shot is predicted again for nine aims spread evenly over ±1°. An event's confidence
is the share of those predictions with the same event (kind, ball, and the other ball
or pocket) at the same place in that ball's sequence of events.

### Manual aim

Chosen option: "Drag the aim point in either view, with keys for fine turns", because
dragging a point is the natural gesture in both the camera and the top-down view, and
keys give the 0.1° steps that a mouse on an angled view cannot.

The aim is a point on the table: pressing or dragging the left mouse button in either
window moves it, and the aim runs from the cue ball through it. In the camera view the
mouse position is mapped onto the plane of the ball centres. `,` and `.` turn the aim
by 0.1° about the cue ball, `<` and `>` by 1°, and `c` clears it. The aim point stays
where it is when balls move, so the aim survives small tracking jitter of the cue
ball. M3 only has to provide another source of an aim direction.

### When the overlay is shown

Chosen option: "Only while the table is settled", because this is the README's state
machine (the overlay is hidden while a shot is in progress) and a prediction from
moving balls would be redrawn every frame from positions that are about to change.

### Output interface

Chosen option: "A shot-prediction value drawn by the screen overlay", because the value
is the interface [ADR-0002](0002-initial-prototype-architecture.md#outputs) asks for,
and a registry for a single output would be speculative.

The shot prediction holds each ball's path (a polyline of centres), the ordered events
of each ball (contact, cushion, pocket, miss) with positions and confidence, and the
ghost-ball position. The screen overlay draws it at ball-centre height in the camera
view and in the top-down view: the cue ball's path in white, object balls' paths in
cyan, the ghost ball as a ring, pots in green and misses in red, and uncertain events
(confidence below 0.75) in orange.

### Consequences

* Good, because the prediction is exact geometry, deterministic and fast (about 0.3 ms
  per ray cast and 3 ms with the confidence for a full table, against 130–300 ms for
  detection), and every rule can be tested on constructed shots.
* Good, because the confidence tells the user which predictions survive the target aim
  error, without any speed or spin model.
* Good, because M3 replaces only the aim source and M5 only the physics; the overlay
  and the shot-prediction value stay.
* Bad, because a stun-shot tangent line is wrong for follow and draw shots, throw is
  ignored, and cushions reflect as mirrors, so the cue ball's path after contact and
  any path after a cushion are only rough.
* Bad, because pockets accept any ball that reaches the mouth, including ones that
  would rattle out.
* Bad, because the aim and the cue ball can only be as good as the M1 tracker; when it
  finds no cue ball there is no prediction.
* Neutral, because the overlay is hidden for about half a second whenever the tracker
  briefly reads "moving" (an arm hiding a ball, see
  [ADR-0005](0005-m1-ball-detection-and-tracking-design.md)).

### Confirmation

* Tests on constructed shots: straight and cut shots (object and cue paths at right
  angles, the cut angle), the ghost-ball position, the nearest ball being hit first,
  mirror reflections, pots in corner and side pockets, misses, the event limit, path
  ends at second contacts, and confidence on full and thin hits.
* Tests of the aim (dragging in both views, fine turns, clearing) and of the overlay
  drawn on a synthetic frame, without a display.
* The shots in the real clips are replayed: the aim is taken from the cue ball's first
  movement, and the predicted first contact and object-ball direction are compared
  with what the tracker saw.

## Pros and Cons of the Options

### Pockets

#### Openings in the cushion lines

* Good, because one interval test per cushion hit decides between a pot and a
  reflection, with no extra geometry.
* Good, because the openings follow from the calibrated playfield and the standard
  pocket sizes.
* Bad, because it ignores the jaws, so near-misses at the jaw count as pots.

#### Capture circles at the pocket centres

* Good, because it is simple and independent of the cushions.
* Bad, because a circle has to be tuned so that a ball sliding along a rail is not
  captured too early or too late, and the reflection test still has to know where the
  cushions stop.

#### Full pocket jaw geometry

* Good, because it is the most faithful, including rattles.
* Bad, because the jaw angles and shelf depth are unknown for this table and the
  rattle outcome depends on speed, which v1 does not have.

### Where a path ends

#### At a pocket, another ball, or after a number of cushions

* Good, because every end is a real event and needs no speed.
* Bad, because a path is drawn to its third cushion even when the shot would be too
  soft to get there.

#### After a fixed travelled distance

* Good, because it keeps the overlay short.
* Bad, because the distance is arbitrary, which is a speed assumption in disguise.

### A ball in motion meeting another ball

#### End the path with a contact event

* Good, because it shows what is known (the next ball is hit) and nothing more.
* Bad, because combination shots are not predicted past the second ball.

#### Chain the collisions

* Good, because it would show combination shots.
* Bad, because after the first contact the speeds are unknown, so later outcomes are
  guesses drawn as if they were certain.

### Confidence

#### Agreement across aims within ±1°

* Good, because it is tied to the aim error target and needs no model of the player.
* Bad, because it costs nine extra ray casts per frame (about 3 ms in all).

#### A fixed decay per event

* Good, because it is trivial.
* Bad, because a straight shot and a thin cut get the same confidence.

#### No confidence

* Good, because it is simplest.
* Bad, because ADR-0002 asks for a confidence per event, and the overlay could not mark
  fragile predictions.

### Manual aim

#### Drag the aim point in either view, with keys for fine turns

* Good, because it works in both windows and the keys give fine control.
* Bad, because dragging in the camera view has a coarse resolution at the far end.

#### Drag an angle around the cue ball

* Good, because the drag maps directly to the aim angle.
* Bad, because the resolution depends on how far from the cue ball the mouse is, and
  it is awkward when the cue ball is near the edge of the view.

#### Keyboard only

* Good, because it is precise.
* Bad, because turning to a new target is slow.

### When the overlay is shown

#### Only while the table is settled

* Good, because it follows the README's state machine and never shows a prediction
  from balls in motion.
* Bad, because a false "moving" hides the overlay briefly.

#### Always, from the current tracks

* Good, because the overlay never disappears.
* Bad, because during a shot it would flicker along with the moving balls.

### Output interface

#### A shot-prediction value drawn by the screen overlay

* Good, because the value is already device-agnostic and easy to log and test.
* Bad, because a second output will need a small dispatch layer then.

#### A plugin registry now

* Good, because it is ready for the projector and laser.
* Bad, because its interface would be designed for one implementation.

## More Information

* Pocket mouths: the WPA specification allows 4.5–4.625 in (114–117 mm) for corner
  pockets and 5–5.125 in (127–130 mm) for side pockets, measured between the cushion
  noses.
* The README's state machine (Idle → Aiming → Shot in progress → Settled) is covered as
  far as M2 needs it: aiming is the user's drag, and "shot in progress" is the
  tracker's "moving". M3 adds the cue near the cue ball as the trigger for aiming.
