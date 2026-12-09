---
number: 14
title: Dependency footprint and what pooltrace would implement itself
status: accepted
date: 2026-12-09
---

# Dependency footprint and what pooltrace would implement itself

## Context and Problem Statement

pooltrace installs 40 runtime distributions, 966.5 MB on Linux. Most of that comes from
pooltool, the physics engine chosen in
[ADR-0009](0009-m5-physical-model-design.md), and its dependency tree: panda3d, numba and
llvmlite, scipy and others. pooltool also holds the project at Python 3.13 and brings a
second package index into the lock file. What would pooltrace have to implement itself to
drop dependencies, and is that worth doing, given that shot prediction must lose no
functionality and no precision?

### Footprint

Measured from `uv.lock` and the installed `.venv` on Linux, Python 3.13, with each
distribution's size summed from its `RECORD`:

| Direct dependency    | Transitive | Installed (with tree) | Only through it            |
| -------------------- | ---------: | --------------------: | -------------------------- |
| `pooltool-billiards` |         22 |              635.0 MB | 17 distributions, 402.4 MB |
| `opencv-python`      |          1 |              358.5 MB | itself, 301.0 MB           |
| `panda3d` (pin only) |          0 |              171.3 MB | (inside pooltool's tree)   |
| `numpy`              |          0 |               57.5 MB | shared                     |
| `uvicorn[standard]`  |         11 |               25.3 MB | 6 distributions, 20.6 MB   |
| `fastapi`            |         10 |               10.0 MB | 4 distributions, 1.4 MB    |
| `pydantic`           |          4 |                7.7 MB | shared with fastapi        |

Dropping pooltool would remove 18 distributions and 573.7 MB (59% of the install):
panda3d 171.3, llvmlite 168.5, scipy 111.9, pooltool 55.1, pillow 20.4, h5py 17.2,
numba 15.3, panda3d-simplepbr 5.0, pygments 4.6, and nine small ones (msgpack, rich,
numpy-quaternion, cattrs, markdown-it-py, attrs, panda3d-gltf, mdurl, msgpack-numpy).

### What pooltrace uses of pooltool

Only `simulation.py` imports it. It builds a `Table` from `PocketTableSpecs` (the
profile's size, cushions and pockets), creates each `Ball` with the profile's rolling
resistance `u_r` and cushion restitution `e_c`, sets the cue with speed, direction and tip
offsets `a` (side) and `b` (follow/draw), runs `pt.simulate` and `pt.continuize`, and
reads back events (`ball_ball`, `ball_linear_cushion`, `ball_circular_cushion`,
`ball_pocket`) and sampled positions. `cushion_bounce` replays single bounces for
`measure-table`. Cue elevation is always `theta=0.0`: pooltrace does not use massé or
jump shots today.

Behind those calls pooltool's default resolver does the physics: sliding, rolling and
spinning motion with analytic event detection (`evolution`, `ptmath`), ball-ball
collisions with Alciatore's speed-dependent friction (throw), the Stronge compliant model
for straight and circular (jaw) cushions, pocket capture, and the cue strike with squirt
and English. The modules involved (`physics`, `evolution`, `ptmath`, `objects`,
`events`, `system`) hold 12,736 of pooltool's 24,850 lines of Python. Their third-party
imports:

| Package            | Imported by the physics core                                                      |
| ------------------ | --------------------------------------------------------------------------------- |
| numba              | 11 files: motion, event solving, polynomial roots, ball-ball and cushion models   |
| scipy              | `physics/resolve/stronge_compliant.py` (the default cushion model), `ptmath/utils.py` |
| numpy-quaternion   | `physics/resolve/sphere_half_space_collision.py`, `ptmath/utils.py`               |
| panda3d and direct | `objects/{ball,cue,table}/render.py`                                              |
| panda3d and rich   | through `pooltool/utils`, which 12 core files import                              |

### Can pooltool's install be slimmed?

Not from outside. Its metadata declares panda3d, panda3d-gltf, panda3d-simplepbr, pillow,
h5py, rich, msgpack, pyyaml, scipy, numpy-quaternion, numba and llvmlite as required, and
`import pooltool` imports `pooltool.ani.image` and `pooltool.interact` at the top level,
while `pooltool/utils/__init__.py` and `pooltool/config/__init__.py` import `panda3d.core`.
Importing pooltool in the project's environment loads panda3d, direct, simplepbr, PIL,
h5py, rich, msgpack, yaml, scipy, quaternion, numba and llvmlite. Overriding the declared
requirements away would only drop panda3d-gltf (0.1 MB). Everything else is needed for
the import to succeed.

### Maintenance and security

`uv run pip-audit` and `pnpm audit` (the project's gates, see
[ADR-0003](0003-static-analysis-and-quality-gates.md)) report no known vulnerabilities on
2026-12-09. pip-audit cannot check panda3d, though: the Linux build is
`1.11.0.dev3702` from panda3d's own archive, not on PyPI, so it is skipped. That
archive publishes no upload dates either, so panda3d is also the one package outside the
7-day release window. pooltool's metadata adds the other constraints: `Requires-Python:
>=3.10, <3.14` (the Python 3.13 hold), `llvmlite>=0.44.0,<0.46` (numba's compiler,
capped), and `rich>=14.0.0,<15.0.0`. The first start after installing waits about 20 s
for numba to compile ([ADR-0009](0009-m5-physical-model-design.md)).

There is also a hidden input. When `pt.simulate` gets no engine it uses
`Resolver.default()`, which reads `~/.config/pooltool/physics/resolver.yaml` and writes
it if it is missing. The physics pooltrace runs can therefore differ between machines.

| Dependency           | Maintenance and security burden                                                     | Replacing it                                                     |
| -------------------- | ----------------------------------------------------------------------------------- | ---------------------------------------------------------------- |
| `pooltool-billiards` | caps Python below 3.14 and llvmlite below 0.46; brings panda3d, which pip-audit cannot check and the release window cannot cover; numba's first compile; `resolver.yaml` | see the physics options below: large, and precision at risk       |
| `opencv-python`      | on PyPI, audited, in the window; large native wheel (Qt/X11 109 MB, FFmpeg 52 MB, OpenBLAS 50 MB) | not feasible: it is the whole vision pipeline and the GUI shell |
| `numpy`              | on PyPI, audited, in the window                                                     | not feasible: the core's array type                              |
| `fastapi`, `pydantic`| on PyPI, audited, in the window                                                     | possible but no gain: the REST and WebSocket API, its schema and the generated web types rest on them |
| `uvicorn[standard]`  | on PyPI, audited, in the window                                                     | the `[standard]` extra could go (below)                          |
| web `devDependencies`| build and CI only (13 direct, 172 in the lock, about 259 MB of `node_modules`); `pnpm audit`, the window and Dependabot | not shipped: the bundle contains only Svelte's compiled runtime |

How the other runtime dependencies are used:

* **opencv-python** is used throughout: capture and video files, calibration, ball and
  cue detection, and the OpenCV GUI shell (`cv2.imshow`, `waitKey` and mouse callbacks in
  `cli.py` and `manual.py`). Its Qt and X11 libraries serve only that GUI. FFmpeg's
  codecs read the clips.
* **fastapi, pydantic and uvicorn** serve `pooltrace serve` (REST, WebSocket, MJPEG).
  `uvicorn[standard]` adds uvloop (16.5 MB), httptools, watchfiles and python-dotenv on
  top of websockets, which the WebSocket needs.
* **numpy** is the core's array type.

### How well the physics is checked today

`tests/test_simulation.py` checks behaviour with coarse thresholds: follow stops more than
100 mm past the ghost ball, draw more than 50 mm before it, side spin moves the stop by
more than 50 mm, and the straight-shot ghost ball is within 1 mm. `pooltrace replay`
compares real shots with the simulation, but only as centre-ball hits, on the eight
labelled shots of five local clips. Neither compares two engines with each other, and spin
is checked only qualitatively.

## Decision Drivers

* **No loss of functionality or precision in shot prediction** (hard constraint): the
  same events, paths and stops on the same inputs, including spin, throw, cushions and
  the measured table profiles ([ADR-0010](0010-m6-table-profiles-design.md)).
* **Fewer and smaller dependencies**, fewer package indexes, and no Python version hold.
* **Maintenance and security burden** that a single maintainer can carry.
* **15 fps live** ([ADR-0008](0008-m4-robustness-measurement-and-speed-design.md)): a
  shot takes 8–25 ms in pooltool ([ADR-0009](0009-m5-physical-model-design.md)).

## Considered Options

* Physics engine
  * Keep: pooltool as published
  * Slim down: override pooltool's declared dependencies
  * Replace parts: vendor pooltool's physics core without the viewer
  * Replace pooltool: an in-house physics engine
* Other runtime dependencies
  * Keep them as they are
  * opencv-python-headless instead of opencv-python
  * Plain uvicorn with websockets instead of `uvicorn[standard]`

## Decision Outcome

### Physics engine

Chosen option: "Keep: pooltool as published", because it is the only option that loses
no precision without a large, unverified engine to maintain. Slimming from outside is
impossible, because the import needs nearly the whole tree. Vendoring would remove only
the viewer's packages (about 220 MB) while numba, llvmlite, scipy and quaternion (about
296 MB) stay, at the price of a 12,736-line fork. An in-house engine would have to
re-implement every model listed below and then prove it equal, against a yardstick that
does not exist yet.

What pooltrace would have to implement itself to replace pooltool, recorded so that a
later proposal starts from it:

| Part                 | pooltool's model, as pooltrace uses it                                              |
| -------------------- | ----------------------------------------------------------------------------------- |
| Ball motion          | sliding, rolling and spinning phases with friction `u_s`, `u_r`, `u_sp`; transitions between them |
| Event detection      | analytic times of ball-ball, ball-cushion and ball-pocket events (polynomial roots), in time order |
| Ball-ball collisions | frictional inelastic with Alciatore friction (throw), restitution `e_b`             |
| Cushion collisions   | Stronge compliant model, straight cushions and circular jaws, restitution `e_c` from the profile |
| Pockets              | capture at the profile's pocket geometry                                            |
| Cue strike           | instantaneous point strike from speed, side `a` and follow `b`, with squirt          |
| Cue elevation        | not used today (`theta=0.0`); needed only if massé or jump shots are added          |
| Sampling             | `continuize` at 50 ms and the event positions, for the paths                        |
| Table profile        | pooltool's `PocketTableSpecs` and the `measure-table` bounce replay                 |
| Speed                | the shot in well under the frame budget (pooltool: 8–25 ms after compiling)         |

Any replacement, vendored or in-house, has to pass this equivalence gate before it is
used:

* a differential test that runs pooltool and the candidate on the same fixed set of
  shots: straight and cut ball-ball contacts, straight cushions, jaws, each pocket, speeds
  from 0.5 to 6 m/s, and follow, draw and side from -0.5 to 0.5, on the default profile
  and on a measured one;
* on every shot, the same events in the same order (kind, ball, and other ball or
  pocket); every event and stop position within 2 mm (`REUSE_MM`, the change pooltrace
  already treats as the same prediction); and every path within 2 mm of pooltool's;
* `cushion_bounce` within 1% of pooltool's rebound speed for restitutions 0.5–0.95, so
  that `measure-table` fits the same restitution on its 0.01 grid;
* the existing tests pass, and `pooltrace replay` scores each labelled shot's path and
  stop error no worse than pooltool's by more than 2 mm.

### Other runtime dependencies

Chosen option: "Keep them as they are", because each is used. The large one, OpenCV, is
the vision pipeline itself. Of the two swaps, one drops a feature and the other saves
little.

### Consequences

* Good, because shot prediction stays exactly as measured in
  [ADR-0009](0009-m5-physical-model-design.md) and
  [ADR-0010](0010-m6-table-profiles-design.md), and upgrades stay a version bump.
* Good, because the work a replacement would need, and the gate it must pass, are
  written down with their numbers.
* Bad, because 574 MB and 18 distributions stay installed for physics, including a 3D
  viewer pooltrace does not use, and the project stays on Python 3.13 with panda3d's
  archive as a second index that neither pip-audit nor the release window covers.
* Bad, because pooltool's simulation reads a user-local `resolver.yaml`. Passing
  `pt.simulate` an explicit engine built from pooltool's default resolver would make it
  the same on every machine, and is worth a follow-up change.
* Neutral, because the viewer could become optional upstream in pooltool, with an extra
  for panda3d and the rendering packages and lazy imports. That would remove most of the
  viewer's share without any code here.

### Confirmation

* The per-dependency figures can be measured again from `uv.lock` and the installed
  `.venv` by summing each distribution's `RECORD`. Revisit this decision when pooltool
  makes its viewer optional, when it supports Python 3.14, or when a change needs cue
  elevation.
* A proposal to vendor or replace pooltool comes with a new ADR and the differential test
  above, passing.

## Pros and Cons of the Options

### Physics engine

#### Keep: pooltool as published

* Good, because the precision is pooltool's, as measured against real shots.
* Good, because pooltool's maintainers keep the physics and its numba code.
* Bad, because it brings 18 distributions and 574 MB, panda3d's archive (unaudited, outside
  the release window) and the Python 3.13 hold.

#### Slim down: override pooltool's declared dependencies

uv's `override-dependencies` can remove a declared requirement.

* Good, because pooltool's code would be unchanged.
* Bad, because `import pooltool` imports panda3d, PIL, h5py, rich, msgpack, yaml, scipy
  and quaternion, so only panda3d-gltf (0.1 MB) could go without breaking the import.

#### Replace parts: vendor pooltool's physics core without the viewer

Copy `physics`, `evolution`, `ptmath`, `objects`, `events` and `system` (12,736 lines),
drop `objects/*/render.py`, and cut panda3d and rich out of the `utils` they import.

* Good, because the physics stays the same code, so the equivalence gate is easy to pass.
* Good, because panda3d (171 MB) and its archive, panda3d-simplepbr, panda3d-gltf,
  pillow, h5py and rich could go, about 220 MB, and with them the unaudited package.
* Bad, because numba, llvmlite, scipy and numpy-quaternion (about 296 MB) stay: 11 core
  files are numba-compiled, and the default cushion model imports scipy and quaternions.
* Bad, because pooltrace would maintain a fork of physics code it did not write, and
  merge pooltool's fixes by hand. [ADR-0009](0009-m5-physical-model-design.md) rejected
  this for the same reason.
* Neutral, because the fork's own Python bound would be numba's, not pooltool's. Whether
  that lifts the 3.13 hold was not checked.

#### Replace pooltool: an in-house physics engine

Implement every part in the table above, in numpy and Python or a compiled extension.

* Good, because pooltool's whole tree (574 MB), panda3d's archive and the Python 3.13
  hold could go, and the engine would fit pooltrace exactly.
* Bad, because realistic ball, cushion and spin physics is a large, solved problem: the
  models above are 12,736 lines in pooltool, with numba for speed.
* Bad, because without numba, keeping a shot in 8–25 ms is unproven.
* Bad, because equivalence must be shown against pooltool on every feature, and the
  differential test that would do it does not exist yet. Any gap is a loss of precision.

### Other runtime dependencies

#### Keep them as they are

* Good, because nothing changes.
* Neutral, because each is used, all are on PyPI, audited and inside the release window.

#### opencv-python-headless instead of opencv-python

* Good, because Qt and X11 (109 MB) would go.
* Bad, because the OpenCV GUI shell (`pooltrace` without `serve`) needs them, so a
  feature would be lost. Making it optional would need two OpenCV packages that install
  the same `cv2` module, and they conflict.

#### Plain uvicorn with websockets instead of `uvicorn[standard]`

* Good, because uvloop, httptools, watchfiles and python-dotenv (about 19.5 MB, four
  distributions) would go.
* Bad, because the server would use a slower pure-Python event loop and HTTP parser,
  unmeasured for MJPEG and the WebSocket at 15 fps, and the saving is 2% of the install.

## More Information

* Physics choice and its install: [ADR-0009](0009-m5-physical-model-design.md).
* Table profiles and `measure-table`: [ADR-0010](0010-m6-table-profiles-design.md).
* Server: [ADR-0011](0011-m7-server-mode-design.md). Web app:
  [ADR-0013](0013-m8-web-ui-design.md).
* Quality gates, including `pip-audit` and `deptry`:
  [ADR-0003](0003-static-analysis-and-quality-gates.md). The 7-day release-age window is
  `exclude-newer` in `pyproject.toml` and `minimumReleaseAge` in
  `web/pnpm-workspace.yaml`.
