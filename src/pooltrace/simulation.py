"""Shot prediction with the pooltool physics engine (ADR-0009), on a table profile (ADR-0010).

pooltool simulates the shot (sliding, rolling, spin, throw, cushions and pockets) until
every ball has stopped; this module turns the result into the same ``ShotPrediction``
value as the geometric model of ADR-0006, so the overlay and ``pooltrace replay`` do not
change. Each moving ball's path is a polyline of its centre in table millimetres, its
events are contacts, cushions, pots and, new with the physics, where it stops.

pooltool's frame has x across the table and y along it, in metres; pooltrace's has x
along the table, in millimetres, so positions and directions swap axes on the way in and
out.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import numpy as np
import pooltool as pt
import pooltool.constants as pt_constants
from pooltool.objects.table.specs import PocketTableSpecs

from pooltrace.physics import BallPath, Event, EventKind, ShotPrediction, predict_shot
from pooltrace.table import BALL_RADIUS_MM

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pooltrace.profile import TableProfile
    from pooltrace.table import TableSize
    from pooltrace.types import FloatArray

STRIKE_SPEED_RATIO = 1.538
"""pooltool's cue-ball speed just after a centre-ball strike, per unit of cue speed."""
PATH_STEP_S = 0.05
"""Time between path samples; every event's position is added as well."""
DEFAULT_SPEED_MM_S = 1500.0
MIN_SPEED_MM_S = 500.0
MAX_SPEED_MM_S = 6000.0
MIN_PATH_STEP_MM = 0.5
"""Path points closer than this to the previous one are dropped."""
MIN_PATH_POINTS = 2
MAX_TIP_OFFSET = 0.5
"""Largest cue-tip offset from the centre of the ball, in ball radii."""

# Pocket names in pooltool, in pooltrace's pocket order (see physics.pocket_positions):
# pooltool's l/r is pooltrace's y = 0 / y = W, and b/c/t is x = 0 / L/2 / L.
_POCKETS = {"lb": 0, "lc": 1, "lt": 2, "rt": 3, "rc": 4, "rb": 5}
ROLLING_STATE = pt_constants.rolling
_CUSHION_EVENTS = {"ball_linear_cushion", "ball_circular_cushion"}


@dataclass(frozen=True)
class ShotSettings:
    """How the cue ball is struck: the user's choice, since the camera cannot see it."""

    speed_mm_s: float = DEFAULT_SPEED_MM_S
    """The cue ball's speed just after the strike."""
    follow: float = 0.0
    """Cue-tip offset above (+, follow) or below (-, draw) the centre, in ball radii."""
    side: float = 0.0
    """Cue-tip offset right (+) or left (-) of the centre, in ball radii."""

    def describe(self) -> str:
        spin = []
        if self.follow:
            spin.append(f"{'follow' if self.follow > 0 else 'draw'} {abs(self.follow):.1f}")
        if self.side:
            spin.append(f"{'right' if self.side > 0 else 'left'} {abs(self.side):.1f}")
        return f"{self.speed_mm_s / 1000:.2f} m/s, " + (", ".join(spin) or "centre")


def to_pooltool(point_mm: FloatArray) -> tuple[float, float]:
    """A pooltrace table point (mm) in pooltool's frame (m)."""
    return float(point_mm[1]) / 1000.0, float(point_mm[0]) / 1000.0


def from_pooltool(point_m: Any) -> FloatArray:
    """A pooltool point (m) in pooltrace's frame (mm)."""
    return np.array([float(point_m[1]) * 1000.0, float(point_m[0]) * 1000.0])


def pooltool_angle(direction: FloatArray) -> float:
    """pooltool's cue angle phi (degrees from its +x) for a pooltrace direction."""
    return math.degrees(math.atan2(float(direction[0]), float(direction[1]))) % 360.0


def table_specs(profile: TableProfile) -> PocketTableSpecs:
    """pooltool's description of the profile's table (metres and degrees)."""
    mm = 1000.0
    return PocketTableSpecs(
        l=profile.length_mm / mm,
        w=profile.width_mm / mm,
        cushion_width=profile.cushion_width_mm / mm,
        cushion_height=profile.cushion_height_mm / mm,
        corner_pocket_width=profile.corner_width_mm / mm,
        corner_pocket_angle=profile.corner_angle_deg,
        corner_pocket_depth=profile.corner_depth_mm / mm,
        corner_pocket_radius=profile.corner_radius_mm / mm,
        corner_jaw_radius=profile.corner_jaw_radius_mm / mm,
        side_pocket_width=profile.side_width_mm / mm,
        side_pocket_angle=profile.side_angle_deg,
        side_pocket_depth=profile.side_depth_mm / mm,
        side_pocket_radius=profile.side_radius_mm / mm,
        side_jaw_radius=profile.side_jaw_radius_mm / mm,
    )


@dataclass
class Simulator:
    """Simulates shots with pooltool on the table a profile describes (ADR-0010)."""

    profile: TableProfile
    _table: Any = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._table = pt.Table.from_table_specs(table_specs(self.profile))

    @property
    def table(self) -> TableSize:
        return self.profile.table_size

    def predict(
        self,
        cue_mm: FloatArray,
        aim: FloatArray,
        balls: Mapping[int, FloatArray],
        settings: ShotSettings,
        *,
        cue_id: int = 0,
    ) -> ShotPrediction:
        """Simulate the cue ball at ``cue_mm`` struck along ``aim`` with ``settings``."""
        direction = np.asarray(aim, dtype=np.float64) / float(np.hypot(*aim))
        system = self._system(cue_mm, direction, balls, settings, cue_id)
        pt.simulate(system, inplace=True)
        sampled = pt.continuize(system, dt=PATH_STEP_S, inplace=False)
        prediction = _prediction(system, sampled, direction, cue_id)
        return _with_confidence(prediction, self.table, cue_mm, balls, cue_id=cue_id)

    def _system(
        self,
        cue_mm: FloatArray,
        direction: FloatArray,
        balls: Mapping[int, FloatArray],
        settings: ShotSettings,
        cue_id: int,
    ) -> Any:
        objects = {str(cue_id): self._ball(str(cue_id), cue_mm)}
        for ball_id, position in balls.items():
            objects[str(ball_id)] = self._ball(str(ball_id), position)
        system = pt.System(table=self._table, balls=objects, cue=pt.Cue(cue_ball_id=str(cue_id)))
        system.cue.set_state(
            V0=settings.speed_mm_s / 1000.0 / STRIKE_SPEED_RATIO,
            phi=pooltool_angle(direction),
            theta=0.0,
            a=settings.side,
            b=settings.follow,
        )
        return system

    def _ball(self, ball_id: str, position: FloatArray) -> Any:
        return pt.Ball.create(
            ball_id,
            xy=to_pooltool(position),
            u_r=self.profile.rolling_resistance,
            e_c=self.profile.cushion_restitution,
        )

    def warm_up(self) -> float:
        """Simulate a few typical shots so numba compiles before the first frame (it caches
        to disk, so this is slow only after installing). Returns the seconds it took."""
        start = time.perf_counter()
        length, width = self.table.length_mm, self.table.width_mm
        cue = np.array([length * 0.25, width * 0.5])
        layouts = [
            {1: np.array([length * 0.6, width * 0.5])},  # straight
            {1: np.array([length * 0.6, width * 0.55]), 2: np.array([length * 0.8, width * 0.2])},
            {1: np.array([length - 200.0, width - 200.0])},  # towards a corner pocket
        ]
        for spin, balls in zip((0.0, 0.3, -0.3), layouts, strict=True):
            target = next(iter(balls.values()))
            settings = ShotSettings(speed_mm_s=2500.0, follow=spin, side=spin / 2)
            self.predict(cue, target - cue, balls, settings)
        self.predict(cue, np.array([0.3, 1.0]), {}, ShotSettings(speed_mm_s=4000.0))
        return time.perf_counter() - start


BOUNCE_START_MM = 190.0
"""A replayed bounce starts this far from the cushion it runs into."""


def cushion_bounce(
    profile: TableProfile, restitution: float, normal_in_mm_s: float, tangential_in_mm_s: float
) -> float | None:
    """The speed off the cushion (mm/s) of a ball rolling into one with the given speeds
    across and along it, on the profile's table with this restitution (ADR-0010)."""
    table = pt.Table.from_table_specs(table_specs(profile))
    radius = BALL_RADIUS_MM / 1000.0
    # Rolling towards pooltool's x = w cushion (pooltrace's y = W), a quarter of the way
    # along it: halfway between a corner and the side pocket, clear of both.
    start = np.array([(profile.width_mm - BOUNCE_START_MM) / 1000.0, profile.length_mm / 4000.0])
    velocity = np.array([normal_in_mm_s, tangential_in_mm_s, 0.0]) / 1000.0
    spin = np.array([-velocity[1], velocity[0], 0.0]) / radius  # rolling without slipping
    ball = pt.Ball.create("cue", xy=tuple(start), u_r=profile.rolling_resistance, e_c=restitution)
    ball.state.rvw = np.array([[start[0], start[1], radius], velocity, spin])
    ball.state.s = ROLLING_STATE
    system = pt.System(table=table, balls={"cue": ball}, cue=pt.Cue(cue_ball_id="cue"))
    pt.simulate(system, inplace=True)
    for event in system.events:
        final = event.agents[0].final
        if event.event_type.value == "ball_linear_cushion" and isinstance(final, pt.Ball):
            return float(-final.state.rvw[1][0] * 1000.0)
    return None


def _ball_path(sampled: Any, events: Any, ball_id: str) -> FloatArray:
    """The ball's centre at each sample and at each of its events, in time order (mm)."""
    times_points: list[tuple[float, FloatArray]] = [
        (float(state.t), from_pooltool(state.rvw[0]))
        for state in sampled.balls[ball_id].history_cts.states
    ]
    times_points.extend(
        (float(event.time), from_pooltool(agent.final.state.rvw[0]))
        for event in events
        for agent in event.agents
        if agent.id == ball_id and agent.final is not None
    )
    times_points.sort(key=lambda item: item[0])
    points = [times_points[0][1]]
    for _, point in times_points[1:]:
        if float(np.hypot(*(point - points[-1]))) > MIN_PATH_STEP_MM:
            points.append(point)
    return np.array(points)


@dataclass
class _Translation:
    """pooltool's events in pooltrace's terms."""

    events: list[Event] = field(default_factory=list)
    object_ball: int | None = None
    ghost: FloatArray | None = None
    moved: set[str] = field(default_factory=set)


def _translate(system: Any, cue_key: str) -> _Translation:
    out = _Translation(moved={cue_key})
    for event in system.events:
        kind = event.event_type.value
        ids = list(event.ids)
        positions = {
            agent.id: from_pooltool(agent.final.state.rvw[0])
            for agent in event.agents
            if agent.final is not None and agent.id in system.balls
        }
        if kind == "ball_ball":
            first, second = ids
            if out.object_ball is None and cue_key in ids:
                out.object_ball = int(second if first == cue_key else first)
                out.ghost = positions.get(cue_key)
            for ball, other in ((first, second), (second, first)):
                out.moved.add(ball)
                out.events.append(Event(EventKind.CONTACT, int(ball), positions[ball], int(other)))
        elif kind in _CUSHION_EVENTS:
            out.events.append(Event(EventKind.CUSHION, int(ids[0]), positions[ids[0]]))
        elif kind == "ball_pocket":
            ball, pocket = ids
            out.moved.add(ball)
            where = positions.get(ball, from_pooltool(system.balls[ball].state.rvw[0]))
            out.events.append(Event(EventKind.POCKET, int(ball), where, _POCKETS.get(pocket)))
    return out


def _prediction(system: Any, sampled: Any, direction: FloatArray, cue_id: int) -> ShotPrediction:
    """Turn a simulated pooltool system into a ShotPrediction."""
    cue_key = str(cue_id)
    found = _translate(system, cue_key)
    events = found.events
    potted = {event.ball for event in events if event.kind is EventKind.POCKET}
    paths = []
    for ball in sorted(found.moved, key=lambda key: key != cue_key):
        points = _ball_path(sampled, system.events, ball)
        if len(points) < MIN_PATH_POINTS:
            continue
        paths.append(BallPath(int(ball), points, is_cue=ball == cue_key))
        if int(ball) not in potted:
            events.append(Event(EventKind.STOP, int(ball), points[-1]))
    if found.object_ball is None and cue_id not in potted:
        cue_path = next(path for path in paths if path.is_cue)
        events.append(Event(EventKind.MISS, cue_id, cue_path.points_mm[-1]))
    ordered = sorted(events, key=lambda event: event.ball != cue_id)  # stable: per ball, in time
    return ShotPrediction(direction, tuple(paths), tuple(ordered), found.ghost, found.object_ball)


def _with_confidence(
    prediction: ShotPrediction,
    table: TableSize,
    cue_mm: FloatArray,
    balls: Mapping[int, FloatArray],
    *,
    cue_id: int,
) -> ShotPrediction:
    """Every event gets the geometric ±1° confidence of the first contact (ADR-0009)."""
    geometric = predict_shot(table, cue_mm, prediction.aim, balls, cue_id=cue_id)
    first = next((e for e in geometric.events if e.ball == cue_id), None)
    if first is None:
        return prediction
    same = first.kind is EventKind.CONTACT and first.other == prediction.object_ball
    confidence = first.confidence if same or prediction.object_ball is None else 0.5
    return replace(
        prediction, events=tuple(replace(e, confidence=confidence) for e in prediction.events)
    )


SPEED_STEP_MM_S = 250.0
TIP_STEP = 0.1
REUSE_ANGLE_DEG = 0.05
"""A prediction is reused while the aim turns by less than this ..."""
REUSE_MM = 2.0
"""... and every ball stays within this of where it was (ADR-0009)."""
SETTINGS_HELP = "[ ] speed; w x follow/draw; a d side; r centre"


@dataclass(frozen=True)
class _Inputs:
    cue_mm: FloatArray
    angle_deg: float
    balls: dict[int, FloatArray]
    cue_id: int
    settings: ShotSettings

    def close_to(self, other: _Inputs) -> bool:
        if (self.cue_id, self.settings, set(self.balls)) != (
            other.cue_id, other.settings, set(other.balls)
        ):  # fmt: skip
            return False
        turn = abs((self.angle_deg - other.angle_deg + 180.0) % 360.0 - 180.0)
        moved = [float(np.hypot(*(self.cue_mm - other.cue_mm)))] + [
            float(np.hypot(*(position - other.balls[ball])))
            for ball, position in self.balls.items()
        ]
        return turn <= REUSE_ANGLE_DEG and max(moved) <= REUSE_MM


class PhysicalPredictor:
    """Live shot prediction with pooltool: the user's shot settings, and re-simulation only
    when the aim, the settings or a ball's position change (ADR-0009)."""

    def __init__(self, simulator: Simulator, settings: ShotSettings | None = None) -> None:
        self.simulator = simulator
        self.settings = settings or ShotSettings()
        self._last: tuple[_Inputs, ShotPrediction] | None = None
        self.simulations = 0

    def __call__(
        self,
        cue_mm: FloatArray,
        direction: FloatArray,
        balls: Mapping[int, FloatArray],
        cue_id: int,
    ) -> ShotPrediction:
        inputs = _Inputs(
            np.asarray(cue_mm, dtype=np.float64),
            math.degrees(math.atan2(float(direction[1]), float(direction[0]))),
            {ball: np.asarray(position, dtype=np.float64) for ball, position in balls.items()},
            cue_id,
            self.settings,
        )
        if self._last is not None and inputs.close_to(self._last[0]):
            return self._last[1]
        prediction = self.simulator.predict(cue_mm, direction, balls, self.settings, cue_id=cue_id)
        self.simulations += 1
        self._last = (inputs, prediction)
        return prediction

    def describe(self) -> str:
        return self.settings.describe()

    def handle_key(self, key: int) -> bool:
        """Apply a shot-settings key; return whether the key was one of them."""
        s = self.settings
        changes = {
            ord("["): replace(s, speed_mm_s=s.speed_mm_s - SPEED_STEP_MM_S),
            ord("]"): replace(s, speed_mm_s=s.speed_mm_s + SPEED_STEP_MM_S),
            ord("w"): replace(s, follow=s.follow + TIP_STEP),
            ord("x"): replace(s, follow=s.follow - TIP_STEP),
            ord("d"): replace(s, side=s.side + TIP_STEP),
            ord("a"): replace(s, side=s.side - TIP_STEP),
            ord("r"): replace(s, follow=0.0, side=0.0),
        }
        if key not in changes:
            return False
        new = changes[key]
        self.settings = ShotSettings(
            speed_mm_s=min(max(new.speed_mm_s, MIN_SPEED_MM_S), MAX_SPEED_MM_S),
            follow=round(min(max(new.follow, -MAX_TIP_OFFSET), MAX_TIP_OFFSET), 2),
            side=round(min(max(new.side, -MAX_TIP_OFFSET), MAX_TIP_OFFSET), 2),
        )
        return True
