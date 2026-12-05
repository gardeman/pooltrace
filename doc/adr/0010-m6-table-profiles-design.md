---
number: 10
title: M6 table profiles design
status: accepted
date: 2026-12-05
---

# M6 table profiles design

## Context and Problem Statement

Milestone M6 ("Table profiles") makes the table that pooltrace plays on replaceable.
Since M5 ([ADR-0009](0009-m5-physical-model-design.md)) the physical model knows
the playfield size from the calibration. Everything else about how the table plays is
fixed in `simulation.py`:

* The rolling resistance (0.0087) and cushion restitution (0.65) are module constants,
  measured on the clips of one table.
* The pocket and cushion geometry are pooltool's defaults. pooltool's
  `PocketTableSpecs` takes every dimension (cushion width and height, and each pocket's
  width, angle, depth, radius and jaw radius), but only the length and width are
  passed in.
* The measurements were made by one-off scripts that are not part of the product.

Another table, or the same table recalibrated, needs a different set of values, and
a way to measure them.

## Decision Drivers

* **A table is data, not code:** switching tables must not need a code change.
* **Measured, not assumed** ([ADR-0009](0009-m5-physical-model-design.md)):
  measuring a table should be a command, with every measurement listed.
* **Editable by hand:** pocket sizes cannot be measured from the camera yet, so a
  person will type them in.
* **One source of truth for the size:** the calibration already detects the size and
  maps the image to table millimetres with it
  ([ADR-0004](0004-m0-capture-and-calibration-design.md)).
* **15 fps live** ([ADR-0008](0008-m4-robustness-measurement-and-speed-design.md)):
  a profile is read once at start-up.

## Considered Options

* Profile format
  * A TOML file
  * A JSON file, like the calibration
  * Python constants, one module per table
* The default profile
  * A TOML file shipped inside the package
  * Defaults in code
* Size in the profile and in the calibration
  * The profile states the size, and a mismatch with the calibration is an error
  * The profile's size replaces the calibration's
  * No size in the profile
* Tracks for measuring
  * Detect every frame in full, then track (the M5 method)
  * The live pipeline's incremental tracks
* Fitting the cushion restitution
  * Replay each measured bounce in pooltool on the profile's table
  * Use the measured ratio of normal speeds directly

## Decision Outcome

A table is a profile file that the simulation is built from, and measuring a table is
a command that writes one. The work is split as follows:

| Module                  | Responsibility                                                     |
| ----------------------- | ------------------------------------------------------------------ |
| `pooltrace.profile`     | `TableProfile`: read, write and validate a profile; the default    |
| `pooltrace.measure`     | Free rolls and cushion bounces from tracks, and the two fits       |
| `pooltrace.simulation`  | Builds the pooltool table and balls from a `TableProfile`          |
| `pooltrace.cli`         | `--profile` for `run` and `replay`, and `measure-table`            |

### Profile format

Chosen option: "A TOML file", because people will edit pocket sizes by hand, and TOML
allows comments and units in the key names. Python reads it with the standard
library's `tomllib`. pooltrace writes the few flat sections itself, so no new
dependency is needed.

```toml
name = "home 7ft"
length_mm = 1980.0
width_mm = 990.0

[cloth]
rolling_resistance = 0.0087

[cushions]
restitution = 0.65
width_mm = 50.8
height_mm = 36.6

[pockets]
corner_width_mm = 118.0
corner_angle_deg = 5.3
# and the depth, radius and jaw radius of the corner and side pockets
```

All lengths are in millimetres, like the rest of pooltrace. They are converted to
pooltool's metres when the simulation builds its table. A file that is missing a key,
has an unknown one, or has a value outside its plausible range is refused with a
message naming the key.

### The default profile

Chosen option: "A TOML file shipped inside the package", because it is the same
format users copy and edit, and the code holds no second copy of the values. The
default (`src/pooltrace/profiles/default.toml`) is the 7 ft table of the clips, with the
M5 values and pooltool's 7 ft pocket and cushion geometry.

### Size in the profile and in the calibration

Chosen option: "The profile states the size, and a mismatch with the calibration is an
error", because the calibration's homography is built from its size, so the two must
agree. A silent override would put the balls and the cushions in different places.

`pooltrace run` and `pooltrace replay` take `--profile PATH`, defaulting to the shipped
profile. They stop with a message naming both sizes when the profile's length or width
differs from the calibrated table's by more than 1%. Tables that are not one of the
standard sizes stay out of scope: the calibration still snaps to 7, 8 or 9 ft.

### Tracks for measuring

Chosen option: "Detect every frame in full, then track (the M5 method)", because the
M5 values were measured that way, and it finds every ball in every frame, including
slow rolls far from where the live pipeline last saw them. Measuring is offline, so its
speed matters less: it takes several minutes per minute of 1080p video.

`pooltrace measure-table` calibrates each clip like `pooltrace replay` (from
`--calibration` or an assumed field of view, `--fov`, default 70°). It finds:

* **Free rolls:** a ball that stays within 6 mm for 0.5 s after moving at 40 mm/s or
  more. Its last second is projected onto a fitted line. The distance to the stop is
  fitted with s = s_stop − (a/2)·τ² + c₁τ + c₀, and the rolling resistance is a / g.
  Rolls with a line residual of 8 mm or more, or less than 40 mm travelled, are listed
  but not used.
* **Cushion bounces:** a ball that comes within 25 mm of a cushion line, approaching at
  150 mm/s or more and leaving at 50 mm/s or more across it. Its velocity is fitted over
  0.06–0.25 s on each side.

The rolling resistance is the median of the used rolls. Each roll and bounce is
printed, and the result is written to `--out` as a copy of the base profile
(`--profile`) with the two values replaced. A `[measured]` section records the clips,
the counts and the spread.

### Fitting the cushion restitution

Chosen option: "Replay each measured bounce in pooltool on the profile's table",
because pooltool's restitution is not the ratio of normal speeds: friction at the
cushion and the ball's spin also change the outgoing speed. Each bounce is simulated
as a rolling ball with the measured incoming velocity, for restitution values from
0.40 to 0.95 in steps of 0.01. The value with the smallest RMS error in the outgoing
normal-speed ratio is chosen.

Each bounce is replayed a quarter of the way along a long cushion, clear of every
pocket. The M5 fit replayed its bounces level with a side pocket, so slow, straight
bounces fell into the pocket and were left out. Replayed clear of the pockets, the same
14 bounces fit best at 0.69 (RMS 0.11) rather than 0.65. The default profile keeps the
M5 value until the table is measured again with a calibrated camera.

### Consequences

* Good, because another table is a profile file, and `measure-table` turns recorded
  clips into one, with every measurement listed.
* Good, because pocket and cushion geometry reach the physics, so tight or generous
  pockets are predicted as such.
* Bad, because pocket and cushion dimensions are still typed in by hand.
* Bad, because measuring takes minutes, since every frame is searched in full.
* Neutral, because non-standard table sizes still need a calibration change.

### Confirmation

* Tests: a profile is read, written and read back unchanged; a bad file is refused
  with the key named; the simulation's pooltool table has the profile's dimensions and
  values; a narrower pocket stops a pot that a wider one allows; a mismatched size is
  refused. Rolls and bounces are found in synthetic tracks with a known deceleration
  and restitution, and the fits recover them.
* `pooltrace measure-table` on the five local clips gives the M5 values: rolling
  resistance within 0.0005 of 0.0087, cushion restitution within 0.05 of 0.65.
* `pooltrace replay` with the default profile still runs at 67 ms or less per frame
  (median).

## Pros and Cons of the Options

### Profile format

#### A TOML file

* Good, because it is readable and allows comments.
* Bad, because the standard library cannot write it, so pooltrace formats it itself.

#### A JSON file, like the calibration

* Good, because it matches the calibration file and is written by the standard library.
* Bad, because it allows no comments and is awkward to edit by hand.

#### Python constants, one module per table

* Good, because no parsing is needed.
* Bad, because switching tables would be a code change.

### The default profile

#### A TOML file shipped inside the package

* Good, because it is an example of the format and the values live in one place.
* Bad, because it has to be included in the package data.

#### Defaults in code

* Good, because it needs no file.
* Bad, because the values would exist twice, in code and in the documentation.

### Size in the profile and in the calibration

#### The profile states the size, and a mismatch with the calibration is an error

* Good, because a profile cannot be used on the wrong table by mistake.
* Bad, because the size is stated in two places.

#### The profile's size replaces the calibration's

* Good, because the profile alone describes the table.
* Bad, because the image-to-table mapping would no longer match the physics.

#### No size in the profile

* Good, because the size is stated once.
* Bad, because a profile would no longer describe one table, and the pocket geometry
  depends on the table.

### Tracks for measuring

#### Detect every frame in full, then track (the M5 method)

* Good, because it reproduces the M5 measurements and sees every ball in every frame.
* Bad, because it is slow.

#### The live pipeline's incremental tracks

* Good, because it is several times faster.
* Bad, because it searches near the last positions and is tuned for aiming, not for
  measuring slow rolls and bounces, and it was not used for the M5 values.

### Fitting the cushion restitution

#### Replay each measured bounce in pooltool on the profile's table

* Good, because the value means what pooltool means by it.
* Bad, because it costs several hundred short simulations.

#### Use the measured ratio of normal speeds directly

* Good, because it is simple.
* Bad, because in pooltool that ratio is lower than the restitution (0.59 against 0.65
  on the clips), so balls would come off the cushions too slowly.

## More Information

* pooltool's table specification:
  <https://pooltool.readthedocs.io/en/latest/resources/table_specs.html>
* Extends [ADR-0009](0009-m5-physical-model-design.md), whose measurements become the
  default profile.
