"""Measuring a table's cloth and cushions from recorded clips (ADR-0010).

Every frame is searched in full for balls, which are then tracked, as for the M5
measurements of ADR-0009. Two kinds of motion are picked out of the tracks:

* free rolls: a ball that comes to rest and stays there. The distance it still has to go
  over its last second gives its deceleration, and the rolling resistance is that
  deceleration over g;
* cushion bounces: a ball that runs into a cushion and comes back off it, with its
  velocity across the cushion fitted before and after.

The rolling resistance is the median of the free rolls. The cushion restitution is
found by replaying every bounce in pooltool for a range of restitutions and keeping the
one that reproduces the measured outgoing speeds best.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import numpy as np

from pooltrace.balls import BallDetector
from pooltrace.simulation import cushion_bounce
from pooltrace.table import BALL_RADIUS_MM
from pooltrace.tracking import BallTracker

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from pooltrace.calibration import Calibration
    from pooltrace.profile import TableProfile
    from pooltrace.table import TableSize
    from pooltrace.types import FloatArray, Image

GRAVITY_MM_S2 = 9810.0
MIN_TRACK_POINTS = 20
REST_MM = 6.0
"""A ball at rest stays within this distance of where it stopped..."""
REST_S = 0.5
"""...for this long."""
REST_MIN_POINTS = 8
MOVING_MM_S = 40.0
"""It must have moved at least this fast in the 0.3 s before it stopped."""
MOVING_WINDOW_S = 0.3
MIN_STOP_GAP_S = 1.0
"""Stops of one ball closer together than this are the same stop."""
ROLL_WINDOW_S = 1.0
"""A roll is fitted over this long before the stop."""
MIN_ROLL_POINTS = 12
MAX_LINE_RESIDUAL_MM = 8.0
"""Rolls that curve (spin, or a tracking mistake) more than this are listed but not used."""
MIN_TRAVEL_MM = 40.0
"""Rolls shorter than this are listed but not used."""

CUSHION_NEAR_MM = 25.0
"""A bounce comes this close to a cushion line (the ball's centre one radius out)."""
BOUNCE_FIT_S = (0.06, 0.25)
"""Velocities are fitted over this window on each side of the bounce..."""
MIN_BOUNCE_POINTS = 3
APPROACH_MM_S = 150.0
"""...and the ball must approach the cushion at least this fast..."""
LEAVE_MM_S = 50.0
"""...and leave it at least this fast."""
RESTITUTIONS = tuple(round(0.40 + 0.01 * i, 2) for i in range(56))
"""The cushion restitutions tried, 0.40 to 0.95."""

# The cushion lines a ball's centre touches: (axis across the cushion, at the far end of
# that axis, direction into the table, name).
_CUSHIONS = (
    (1, False, 1, "y = 0"),
    (0, True, -1, "x = L"),
    (1, True, -1, "y = W"),
    (0, False, 1, "x = 0"),
)


@dataclass(frozen=True)
class Roll:
    """A ball rolling freely to a stop."""

    clip: str
    track: int
    stop_s: float
    travelled_mm: float
    line_residual_mm: float
    deceleration_mm_s2: float

    @property
    def rolling_resistance(self) -> float:
        return self.deceleration_mm_s2 / GRAVITY_MM_S2

    @property
    def used(self) -> bool:
        return self.line_residual_mm < MAX_LINE_RESIDUAL_MM and self.travelled_mm > MIN_TRAVEL_MM


@dataclass(frozen=True)
class Bounce:
    """A ball coming off a cushion."""

    clip: str
    track: int
    time_s: float
    cushion: str
    normal_in_mm_s: float
    """Speed towards the cushion before the bounce."""
    normal_out_mm_s: float
    """Speed away from the cushion after the bounce."""
    tangential_in_mm_s: float
    """Speed along the cushion before the bounce."""

    @property
    def ratio(self) -> float:
        return self.normal_out_mm_s / self.normal_in_mm_s


@dataclass(frozen=True)
class Measurement:
    """What ``pooltrace measure-table`` found, and the two fitted values."""

    clips: tuple[str, ...]
    rolls: tuple[Roll, ...]
    bounces: tuple[Bounce, ...]
    rolling_resistance: float | None
    rolling_resistance_iqr: tuple[float, float] | None
    cushion_restitution: float | None
    restitution_rms: float | None

    @property
    def used_rolls(self) -> list[Roll]:
        return [roll for roll in self.rolls if roll.used]


Histories = dict[int, "FloatArray"]
"""Each track's visible positions: rows of (time s, x mm, y mm)."""


def detect_clip(frames: Iterable[Image], calibration: Calibration, fps: float) -> Histories:
    """Search every frame in full for balls and track them (ADR-0010)."""
    detector, tracker = BallDetector(calibration), BallTracker()
    rows: dict[int, list[tuple[float, float, float]]] = {}
    for index, frame in enumerate(frames):
        time_s = index / fps
        for track in tracker.update(detector.detect(frame), time_s):
            if track.visible:
                x, y = track.position_mm
                rows.setdefault(track.id, []).append((time_s, float(x), float(y)))
    return {track: np.array(points) for track, points in rows.items()}


def find_rolls(clip: str, histories: Histories) -> list[Roll]:
    """Every ball that rolls to a stop and stays there."""
    rolls = []
    for track, history in histories.items():
        if len(history) >= MIN_TRACK_POINTS:
            rolls += [Roll(clip, track, *fit) for fit in _stops(history)]
    return rolls


def _stops(history: FloatArray) -> list[tuple[float, float, float, float]]:
    times, points = history[:, 0], history[:, 1:]
    steps = np.r_[0.0, np.hypot(*np.diff(points, axis=0).T)]
    speeds = steps / np.r_[1.0, np.diff(times)]
    found, last_stop = [], -np.inf
    for i in range(10, len(times)):
        later = (times > times[i]) & (times < times[i] + REST_S)
        if later.sum() < REST_MIN_POINTS:
            continue
        if np.max(np.hypot(*(points[later] - points[i]).T)) > REST_MM:
            continue
        before = (times >= times[i] - MOVING_WINDOW_S) & (times < times[i])
        if times[i] - last_stop < MIN_STOP_GAP_S or before.sum() < 3:  # noqa: PLR2004
            continue
        if speeds[before].max() < MOVING_MM_S:
            continue
        last_stop = times[i]
        fit = _roll_fit(times, points, i)
        if fit is not None:
            found.append((round(float(times[i]), 2), *fit))
    return found


def _roll_fit(
    times: FloatArray, points: FloatArray, stop: int
) -> tuple[float, float, float] | None:
    """Travel, straightness and deceleration over the last second before a stop."""
    window = (times >= times[stop] - ROLL_WINDOW_S) & (times <= times[stop])
    if window.sum() < MIN_ROLL_POINTS:
        return None
    rolled = points[window]
    centre = rolled.mean(axis=0)
    direction = np.linalg.svd(rolled - centre)[2][0]
    normal = np.array([-direction[1], direction[0]])
    residual = float(np.abs((rolled - centre) @ normal).max())
    to_go = (rolled - points[stop]) @ direction
    to_go = to_go if to_go[0] < 0 else -to_go  # negative before the stop
    tau = times[stop] - times[window]
    design = np.column_stack([tau**2, tau, np.ones_like(tau)])
    coefficients = np.linalg.lstsq(design, to_go, rcond=None)[0]
    return float(abs(to_go[0])), residual, float(-2.0 * coefficients[0])


def find_bounces(clip: str, histories: Histories, table: TableSize) -> list[Bounce]:
    """Every ball that runs into a cushion and comes back off it."""
    bounces = []
    for track, history in histories.items():
        times, points = history[:, 0], history[:, 1:]
        for axis, far, inward, name in _CUSHIONS:
            extent = table.length_mm if axis == 0 else table.width_mm
            line = extent - BALL_RADIUS_MM if far else BALL_RADIUS_MM
            gap = (points[:, axis] - line) * inward
            for i in range(3, len(times) - 3):
                if gap[i] < CUSHION_NEAR_MM and gap[i] <= gap[i - 1] and gap[i] <= gap[i + 1]:
                    bounce = _bounce(times, points, i, axis, inward)
                    if bounce is not None:
                        bounces.append(
                            Bounce(clip, track, round(float(times[i]), 2), name, *bounce)
                        )
    return bounces


def _bounce(
    times: FloatArray, points: FloatArray, i: int, axis: int, inward: int
) -> tuple[float, float, float] | None:
    low, high = BOUNCE_FIT_S
    pre = (times >= times[i] - high) & (times <= times[i] - low)
    post = (times >= times[i] + low) & (times <= times[i] + high)
    if pre.sum() < MIN_BOUNCE_POINTS or post.sum() < MIN_BOUNCE_POINTS:
        return None
    velocity_in = np.polyfit(times[pre], points[pre], 1)[0]
    velocity_out = np.polyfit(times[post], points[post], 1)[0]
    normal_in, normal_out = velocity_in[axis] * inward, velocity_out[axis] * inward
    if normal_in > -APPROACH_MM_S or normal_out < LEAVE_MM_S:
        return None
    return float(-normal_in), float(normal_out), float(velocity_in[1 - axis])


def fit_rolling_resistance(rolls: Sequence[Roll]) -> tuple[float, tuple[float, float]] | None:
    """The median rolling resistance of the used rolls, and its interquartile range."""
    values = np.array([roll.rolling_resistance for roll in rolls if roll.used])
    if not len(values):
        return None
    quartiles = np.percentile(values, [25, 75])
    return float(np.median(values)), (float(quartiles[0]), float(quartiles[1]))


def fit_restitution(bounces: Sequence[Bounce], profile: TableProfile) -> tuple[float, float] | None:
    """The cushion restitution whose simulated bounces match the measured ones best, and
    the RMS error of the outgoing speed ratio there."""
    if not bounces:
        return None
    best: tuple[float, float] | None = None
    for restitution in RESTITUTIONS:
        errors = []
        for bounce in bounces:
            out = cushion_bounce(
                profile, restitution, bounce.normal_in_mm_s, bounce.tangential_in_mm_s
            )
            if out is not None:
                errors.append((out - bounce.normal_out_mm_s) / bounce.normal_in_mm_s)
        if errors:
            rms = float(np.sqrt(np.mean(np.square(errors))))
            if best is None or rms < best[1]:
                best = (restitution, rms)
    return best


def measure(clips: dict[str, Histories], table: TableSize, profile: TableProfile) -> Measurement:
    """Rolls, bounces and the two fits over the tracks of several clips."""
    rolls = tuple(roll for clip, histories in clips.items() for roll in find_rolls(clip, histories))
    bounces = tuple(
        bounce
        for clip, histories in clips.items()
        for bounce in find_bounces(clip, histories, table)
    )
    rolling = fit_rolling_resistance(rolls)
    restitution = fit_restitution(bounces, profile)
    return Measurement(
        tuple(clips),
        rolls,
        bounces,
        rolling[0] if rolling else None,
        rolling[1] if rolling else None,
        restitution[0] if restitution else None,
        restitution[1] if restitution else None,
    )


def measured_profile(base: TableProfile, measurement: Measurement, name: str) -> TableProfile:
    """``base`` with the measured values, and a record of how they were measured. A value
    that could not be measured keeps the base profile's."""
    record: dict[str, object] = {
        "date": datetime.now(UTC).date().isoformat(),
        "clips": list(measurement.clips),
        "rolls_found": len(measurement.rolls),
        "rolls_used": len(measurement.used_rolls),
        "bounces": len(measurement.bounces),
    }
    values: dict[str, object] = {"name": name, "measured": record}
    if measurement.rolling_resistance is not None and measurement.rolling_resistance_iqr:
        values["rolling_resistance"] = round(measurement.rolling_resistance, 4)
        record["rolling_resistance_iqr"] = [round(q, 4) for q in measurement.rolling_resistance_iqr]
    else:
        record["rolling_resistance"] = "not measured, kept from the base profile"
    if measurement.cushion_restitution is not None and measurement.restitution_rms is not None:
        values["cushion_restitution"] = measurement.cushion_restitution
        record["restitution_rms"] = round(measurement.restitution_rms, 3)
    else:
        record["cushion_restitution"] = "not measured, kept from the base profile"
    return base.with_values(**values)


def format_measurement(measurement: Measurement) -> str:
    """Every roll and bounce, and the two fits, as ``pooltrace measure-table`` prints them."""
    lines = [
        "free rolls (fitted over the last second before the stop):",
        (
            "  clip        track  stop s  travelled mm  line residual mm  decel mm/s2  "
            "rolling resistance"
        ),
    ]
    lines += [
        f"  {r.clip:<11} {r.track:>5}  {r.stop_s:6.2f}  {r.travelled_mm:12.0f}  "
        f"{r.line_residual_mm:16.1f}  {r.deceleration_mm_s2:11.0f}  {r.rolling_resistance:.4f}"
        + ("" if r.used else "  (not used)")
        for r in measurement.rolls
    ]
    if measurement.rolling_resistance is not None and measurement.rolling_resistance_iqr:
        low, high = measurement.rolling_resistance_iqr
        lines.append(
            f"rolling resistance: {measurement.rolling_resistance:.4f} (median of "
            f"{len(measurement.used_rolls)} used rolls, IQR {low:.4f}-{high:.4f})"
        )
    else:
        lines.append("rolling resistance: no usable free roll found")
    lines += [
        "",
        "cushion bounces (speed across the cushion before and after):",
        "  clip        track  time s  cushion  in mm/s  out mm/s  ratio  along mm/s",
    ]
    lines += [
        f"  {b.clip:<11} {b.track:>5}  {b.time_s:6.2f}  {b.cushion:<7}  {b.normal_in_mm_s:7.0f}  "
        f"{b.normal_out_mm_s:8.0f}  {b.ratio:5.2f}  {b.tangential_in_mm_s:10.0f}"
        for b in measurement.bounces
    ]
    if measurement.cushion_restitution is not None and measurement.restitution_rms is not None:
        ratios = [b.ratio for b in measurement.bounces]
        lines.append(
            f"cushion restitution: {measurement.cushion_restitution:.2f} (replaying "
            f"{len(ratios)} bounces in pooltool, RMS ratio error "
            f"{measurement.restitution_rms:.3f}; measured ratio median {np.median(ratios):.2f})"
        )
    else:
        lines.append("cushion restitution: no cushion bounce found")
    return "\n".join(lines)
