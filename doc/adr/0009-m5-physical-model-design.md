---
number: 9
title: M5 physical model design
status: accepted
date: 2026-12-05
---

# M5 physical model design

## Context and Problem Statement

Milestone M5 ("Physical model: pooltool, speed/spin controls", see the
[README](../../README.md#milestones) and F4) replaces the geometric v1 prediction of
[ADR-0006](0006-m2-shot-prediction-and-manual-aim-design.md) with a physics simulation,
as [ADR-0002](0002-initial-prototype-architecture.md#physics) planned: paths that curve
with spin, follow and draw after contact, throw, realistic cushion rebounds, and where
the balls stop. Speed and spin cannot be seen by the camera, so the user sets them.

What the M5 investigation found:

* **pooltool cannot be installed on the project's Python.** pooltool 0.6.0 (the latest)
  supports Python 3.10–3.13, and on Linux it pins a development build of panda3d (its 3D
  viewer) that is published only on panda3d's own package archive, not on PyPI. With
  Python 3.13 and that archive as an extra index it installs and runs; the project's
  environment is on 3.14.
* **It is fast once compiled, but compiles on first use.** pooltool's physics is
  compiled by numba: the very first simulation in a fresh install took 22 s, and new
  kinds of events compiled for 6–8 s more. With numba's disk cache, a new process starts
  in 0.15 s with occasional 75–100 ms spikes; after that a shot takes 8–25 ms for 1–15
  balls.
* **The table's parameters can be measured from the clips.** Ten balls rolling
  freely to a stop give a rolling resistance of 0.0087 (median; interquartile range
  0.0065–0.0108; pooltool's default is 0.01). Fourteen cushion bounces lose 41% of their
  speed across the cushion (median ratio 0.59); replaying them in pooltool fits a cushion
  restitution of 0.65 (pooltool's default is 0.85).

## Decision Drivers

* **The shot-prediction value stays** ([ADR-0006](0006-m2-shot-prediction-and-manual-aim-design.md#output-interface)):
  the overlay, the cue aim and `pooltrace replay` keep working unchanged.
* **15 fps live** ([ADR-0008](0008-m4-robustness-measurement-and-speed-design.md)):
  the pipeline runs at about 37 ms per frame, leaving about 30 ms.
* **No freezes** while a player aims.
* **Measured, not assumed:** table parameters from the clips, and predictions compared
  with real shots in `pooltrace replay`.
* **Runs on the Mac and in CI (Linux)** from the same lock file.

## Considered Options

* Getting pooltool
  * Pin Python 3.13 and take panda3d from its archive on Linux
  * Vendor pooltool's physics core without the viewer
  * Write our own physics engine
* Compile time
  * Warm up at start-up, with numba's disk cache
  * Simulate in a background process
* When to simulate
  * Only when the shot's inputs change
  * Every frame
* Speed and spin controls
  * Keys for ball speed, follow/draw and side, shown on the view
  * A dialog or sliders in a separate window
* Confidence
  * The geometric ±1° confidence for the first contact, inherited by the rest
  * Simulate the ±1° aims with pooltool
* Table parameters
  * Rolling resistance and cushion restitution measured from the clips
  * pooltool's defaults
* Comparing with real shots
  * Simulate each labelled shot with its measured cue-ball speed and labelled direction
  * Compare only the first contact, as in M4

## Decision Outcome

| Module                    | Responsibility                                                    |
| ------------------------- | ----------------------------------------------------------------- |
| `pooltrace.simulation`    | pooltool behind `ShotPrediction`: frames, units, events, settings |
| `pooltrace.physics`       | The geometric model, kept for the confidence and as a fallback    |
| `pooltrace.shot`          | Shot settings (speed, tip offset) and when to re-simulate         |
| `pooltrace.replay`        | The physical comparison with labelled shots                       |

### Getting pooltool

Chosen option: "Pin Python 3.13 and take panda3d from its archive on Linux", because it
uses pooltool as published, and the project already allows Python 3.11 and later.

The project pins Python 3.13 (`requires-python = ">=3.11,<3.14"`, `.python-version`) and
declares panda3d's archive as an explicit uv index used for panda3d on Linux only, so
`uv sync --locked` works on the Mac (panda3d from PyPI) and in CI.

### Compile time

Chosen option: "Warm up at start-up, with numba's disk cache", because the cache makes
every start after the first fast, and a one-off wait at start-up is better than a freeze
mid-aim.

`pooltrace run` and `pooltrace replay` simulate a few representative shots (a straight
shot, a cut, cushions, a pot) before the first frame, and say so while they do. The first
start after installing waits for numba to compile (about 20 s); later starts take
under a second.

### When to simulate

Chosen option: "Only when the shot's inputs change", because a player holds an aim for
seconds, and the physics then gives the same answer.

The prediction is recomputed when the aim turns by more than 0.05°, the speed or tip
offset changes, or a ball moves by more than 2 mm; otherwise the last prediction is
drawn again.

### Speed and spin controls

Chosen option: "Keys for ball speed, follow/draw and side, shown on the view", because
the player's hands are on the cue and the live view already uses keys for the aim.

The speed is the cue ball's speed just after the strike (0.5–6 m/s, default 1.5 m/s),
which is what a player judges and what `pooltrace replay` measures; pooltool's cue speed
is derived from it. `[` and `]` change it by 0.25 m/s; `w` and `x` move the tip up
(follow) and down (draw), `a` and `d` left and right (side), in tenths of the ball
radius up to 0.5; `r` returns to a centre hit. The current settings are written on the
view.

### Confidence

Chosen option: "The geometric ±1° confidence for the first contact, inherited by the
rest", because it measures what aim errors do to which ball is hit, and nine more
simulations per change (about 135 ms) would cost the frame rate. Later events carry the
first contact's confidence, since they depend on it.

### Table parameters

Chosen option: "Rolling resistance and cushion restitution measured from the clips",
because they differ from pooltool's defaults by 13% and 24%, which moves where balls
stop by a similar share.

The rolling resistance is the deceleration of balls rolling freely to a stop over their
last second (0.0087). The cushion restitution is fitted by replaying each measured
bounce in pooltool (0.65). Sliding friction, ball–ball friction and restitution keep
pooltool's defaults, since the clips cannot separate them.

### Comparing with real shots

Chosen option: "Simulate each labelled shot with its measured cue-ball speed and
labelled direction", because this tests the physics alone: the aim error is already
measured separately (M3, M4).

`pooltrace replay` measures each struck cue ball's speed from its track in the first
0.25 s, simulates the shot from the settled positions with a centre hit, and reports the
distance between the predicted and the tracked cue-ball path up to the first contact and
between the predicted and the actual stopping position. It does the same for the
labelled first object ball, over its first 0.3 s after the contact and where it stops,
and says why when a comparison is not possible (the clip ends first, the ball is potted
or not found).

### Consequences

* Good, because predictions now show distance, follow and draw, side spin, throw and
  where balls stop, and the overlay and replay are unchanged.
* Good, because the table's parameters are measured, and every prediction can be
  compared with real shots in `pooltrace replay`.
* Bad, because the project is held at Python 3.13 until pooltool supports 3.14, and
  depends on panda3d's archive on Linux (about 60 MB, including a 3D viewer that
  pooltrace does not use).
* Bad, because the first start after installing waits about 20 s for numba.
* Bad, because the spin the player actually puts on the ball is unknown; with the wrong
  settings the cue ball's path after contact is wrong, as it was with the stun-shot
  model.
* Neutral, because the parameters come from 10 rolls and 14 bounces at an assumed field
  of view; they should be re-measured with the calibrated camera.

### Confirmation

* Tests: units, axes and pockets mapped correctly; a straight stun shot sends the object
  ball on and stops the cue ball; follow and draw send the cue ball forwards and back; the
  first object ball matches the geometric model on constructed slow stun shots; the
  settings keys; re-simulation only on change.
* `pooltrace replay` on the five clips: the physical comparison per shot, and the time per
  frame (at most 67 ms median).

## Pros and Cons of the Options

### Getting pooltool

#### Pin Python 3.13 and take panda3d from its archive on Linux

* Good, because pooltool is used as published and upgrades are a version bump.
* Bad, because the Python version is held back and a second package index is needed.

#### Vendor pooltool's physics core without the viewer

* Good, because panda3d would not be needed.
* Bad, because the copy would have to be maintained, and the core imports the viewer's
  modules in places.

#### Write our own physics engine

* Good, because it would fit exactly.
* Bad, because realistic ball–ball, cushion and spin physics is a large, solved problem.

### Compile time

#### Warm up at start-up, with numba's disk cache

* Good, because it is simple and later starts are fast.
* Bad, because the first start after installing is slow.

#### Simulate in a background process

* Good, because the live view never waits.
* Bad, because the prediction would lag the aim, and it adds a process to manage.

### When to simulate

#### Only when the shot's inputs change

* Good, because a held aim costs nothing.
* Bad, because a turning aim still costs a simulation per frame.

#### Every frame

* Good, because it is simplest.
* Bad, because it spends 8–25 ms per frame on the same answer.

### Speed and spin controls

#### Keys for ball speed, follow/draw and side, shown on the view

* Good, because it matches the existing key controls.
* Bad, because keys have to be learned.

#### A dialog or sliders in a separate window

* Good, because the settings are visible as controls.
* Bad, because it needs the mouse, which is on the aim, and another window.

### Confidence

#### The geometric ±1° confidence for the first contact, inherited by the rest

* Good, because it is cheap and measures the most important outcome.
* Bad, because later events' own sensitivity to the aim is not measured.

#### Simulate the ±1° aims with pooltool

* Good, because every event gets its own confidence.
* Bad, because it multiplies the simulation cost by ten.

### Table parameters

#### Rolling resistance and cushion restitution measured from the clips

* Good, because they describe this table.
* Bad, because they rest on few measurements at an assumed field of view.

#### pooltool's defaults

* Good, because they need no measurement.
* Bad, because they describe a different table.

### Comparing with real shots

#### Simulate each labelled shot with its measured cue-ball speed and labelled direction

* Good, because it isolates the physics from the aim.
* Bad, because the spin of each real shot is unknown, so the cue ball's path after
  contact will differ for follow and draw shots.

#### Compare only the first contact, as in M4

* Good, because it is already built.
* Bad, because it says nothing about distances, which is what the physics adds.

## More Information

* pooltool: <https://github.com/ekiefl/pooltool> (0.6.0). Its frame has x across the table
  and y along it; pooltrace's has x along the table, so the axes are swapped.
* The individual measurements (each roll and each bounce) and the fitting details are
  listed in the pull request that introduced this ADR (#10).
