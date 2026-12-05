# Usage

## Aiming

While a player aims, **the cue at the cue ball gives the aim**: the detected shaft is
marked in yellow, and the prediction is drawn faintly until the aim is steady ("locked").
The cue's elevation cannot be seen from one camera, so it is assumed
(`--cue-elevation DEG`, default 10°); a wrong elevation turns the aim by up to about a
degree per degree of error ([ADR-0007](adr/0007-m3-cue-detection-and-aim-design.md)).

Without a cue at the cue ball, **aim with the mouse**: press and drag the left button in
either window, and the cue ball is shot from its centre through the mouse point.

| Key | Action |
| --- | --- |
| `,` `.` | turn the aim by 0.1° |
| `<` `>` | turn the aim by 1° |
| `c` | clear the mouse aim |
| `q` | quit |

The prediction uses the last settled positions, stays up while the player leans over the
table, and is hidden once a ball moves, until the table has settled again.

## Reading the prediction

| Drawn | Meaning |
| --- | --- |
| White path | the cue ball |
| Cyan path | the object ball |
| Thin ring | a ghost ball: where the cue ball meets a ball |
| Thick ring | where a ball comes to rest |
| Light green disc on a pocket | a pot |
| Red cross | a miss |
| Orange | an event that a 1° aim error would change |

The line at the bottom names the ball hit and the pot with their confidence, and the
shot settings.

## Speed and spin

The prediction is a physics simulation ([pooltool](https://github.com/ekiefl/pooltool),
[ADR-0009](adr/0009-m5-physical-model-design.md)): balls slow down, follow and draw act
after contact, and side spin changes the angles off cushions. The camera cannot see how
hard or where on the ball you will hit, so set it:

| Key | Action |
| --- | --- |
| `[` `]` | cue-ball speed down or up (0.5–6 m/s, starting at 1.5) |
| `w` `x` | tip up (follow) or down (draw) |
| `a` `d` | tip left or right (side) |
| `r` | back to a centre hit |

`--model geometric` uses the earlier geometric model instead: directions only, stun
shots and mirror cushions ([ADR-0006](adr/0006-m2-shot-prediction-and-manual-aim-design.md)).

## Table profiles

How a table plays comes from a **table profile**: a TOML file with the playfield size,
the pocket and cushion geometry, the cloth's rolling resistance and the cushions'
restitution ([ADR-0010](adr/0010-m6-table-profiles-design.md)). Without `--profile` the
shipped one is used
([`default.toml`](../src/pooltrace/profiles/default.toml), the 7 ft table of the test
clips).

For another table, copy the default, set the size and pocket sizes, and measure the
cloth and cushions from clips of balls rolling to a stop and bouncing off cushions:

```sh
uv run pooltrace measure-table clips/table/*.mp4 --calibration calibration.json --out club.toml
uv run pooltrace run --profile club.toml
```

Every roll and bounce is listed, and the new profile is written with the two measured
values. A profile for another size of table than the calibrated one is refused.
Measuring searches every frame for balls, so it takes several minutes per minute of
video.

## Recording

Record raw clips at the table, for development and tests away from it. Recording first
measures the frame rate the webcam really delivers (about a second), and keeps clips in
real time even if the computer falls behind. `.mp4` clips use H.264 where OpenCV can
write it.

```sh
# Raw webcam clip at the calibrated size; s saves a still, q stops.
uv run pooltrace record clips/shot1.mp4
# Or record while watching the live view (raw frames, without the overlay).
uv run pooltrace run --record clips/shot2.mp4
```

## Scoring recorded clips

`pooltrace replay` runs the live pipeline over each clip without windows and, for each
labelled shot, reports when the shot phase started against the stroke, the cue's aim
against where the cue ball went, the predicted first contact and object-ball direction,
whether the cue ball's track survived to the contact, and the time per frame
([ADR-0008](adr/0008-m4-robustness-measurement-and-speed-design.md)). With the physical
model it also simulates each shot at the cue ball's measured speed and compares the
predicted paths and resting places with the tracked ones.

```sh
uv run pooltrace replay clips/m1/*.mp4 --labels tests/data/m1-shots.json
```

Without `--calibration` it calibrates each clip from its first frame with the labels'
assumed field of view. The labels format is described in
[`tests/data/m1-shots.json`](../tests/data/m1-shots.json).

All options of every command are in the [CLI reference](reference/cli.md).
