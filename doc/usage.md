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
video. How to play the shots in those clips is described next.

### Recording clips for measuring a table

`measure-table` only uses shots it can measure cleanly, and it assumes each ball is
rolling naturally, without spin of its own. Spin it does not know about is blamed on
the cloth or the cushions, so play the measuring shots like this:

1. **Calibrate first, then leave the camera alone.** Calibrate the camera and the
   table, pass the calibration to `measure-table`, and don't move the camera during the
   session.
2. **One ball on the table.** Or keep the other balls well out of its path: a roll or
   a bounce is only used when nothing else happens to the ball.
3. **Hit the centre of the cue ball, or slightly above it.** Never use draw, stun or
   side spin. Let the ball travel a ball's length or two before anything happens, so it
   is rolling naturally.
4. **Rolls to a stop (the cloth):** soft to medium shots along the table that end in
   open cloth, away from the cushions. The ball must travel at least 40 mm, roll in a
   straight line, and then lie still for half a second before the next shot. A ball
   still sliding from backspin slows down about 20 times faster than a rolling one, so
   it would make the cloth seem slower than it is.
5. **Cushion bounces (the cushions):** medium-speed shots into the long and the short
   cushions, from straight on to about 45°. Stay clear of the pockets and their jaws.
   The ball must reach the cushion at 150 mm/s or more and leave at 50 mm/s or more,
   with a quarter of a second of free rolling on both sides of the bounce. A ball with
   side spin or leftover backspin rebounds differently from a naturally rolling one.
6. **Take plenty of shots:** 10 to 20 rolls and 10 to 20 bounces, spread over the
   table, since cloth wears unevenly. Several shots can go in one clip.

`measure-table` lists every roll and bounce it found, and marks the rolls it did not
use (too short, or curving). Shots that are missing from the list did not qualify, so a
session can be checked before its profile is used.

To check the predictions afterwards, record **separate** clips with shots of known
spin (centre, follow and draw) and score them with
[`pooltrace replay`](#scoring-recorded-clips). Clips that were used to measure the
table can't also show whether the measurement predicts well.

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
