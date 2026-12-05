"""Geometric shot prediction: ray casting, ghost-ball contact, cushions and pockets.

The v1 model of ADR-0002, with the choices of ADR-0006. Everything works on ball
centres in table millimetres: a centre reflects off the cushion lines one ball radius
inside the playfield edge, is potted when it reaches a cushion line inside a pocket
opening, and meets another ball when the centres are one diameter apart. At the cue
ball's first contact the object ball leaves along the line of centres and the cue ball
along the tangent line (a stun shot). Without speed or spin, paths end at a pocket, at
another ball or at their ``max_cushions``-th cushion, and the prediction says where balls
go, not how far.
"""

from __future__ import annotations

import enum
import math
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

import numpy as np

from pooltrace.table import BALL_DIAMETER_MM, BALL_RADIUS_MM

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pooltrace.table import TableSize
    from pooltrace.types import FloatArray

MAX_CUSHIONS = 3
"""Cushions a path may reflect off before it ends (ADR-0002: up to N events, N = 3)."""
CONFIDENCE_SPREAD_DEG = 1.0
"""Aims within this angle either side of the aim are predicted for the confidence; it is
the aim error target."""
CONFIDENCE_AIMS = 9
FULL_HIT_SIN = 0.05
"""A cut whose sine is below this (about 3°) is a full hit: the cue ball keeps under 5%
of its speed, so it is shown stopping at the contact instead of rolling off at 90°."""
_EPS = 1e-9


class EventKind(enum.StrEnum):
    CONTACT = "contact"
    """The moving ball reaches another ball (``other`` is that ball's ID)."""
    CUSHION = "cushion"
    POCKET = "pocket"
    """The moving ball is potted (``other`` is the pocket index)."""
    MISS = "miss"
    """The cue ball ends its path without touching another ball."""
    STOP = "stop"
    """The ball comes to rest (physical model only, ADR-0009)."""


@dataclass(frozen=True)
class PocketSizes:
    """Pocket mouths between the cushion noses (WPA: corner 114 to 117 mm, side 127 to 130 mm)."""

    corner_mouth_mm: float = 116.0
    side_mouth_mm: float = 129.0

    @property
    def corner_opening_mm(self) -> float:
        """How far a corner pocket opens each of its cushion lines from the corner."""
        return self.corner_mouth_mm / math.sqrt(2.0)


@dataclass(frozen=True)
class Event:
    """Something that happens to one moving ball."""

    kind: EventKind
    ball: int
    position_mm: FloatArray
    """The moving ball's centre when it happens."""
    other: int | None = None
    """The ball reached (contact) or the pocket index (pocket)."""
    confidence: float = 1.0
    """Share of aims within ±``CONFIDENCE_SPREAD_DEG`` that predict the same event."""


@dataclass(frozen=True)
class BallPath:
    """The centre path of one ball that moves."""

    ball: int
    points_mm: FloatArray
    """Nx2 polyline of centres, from the start to where the path ends."""
    is_cue: bool


@dataclass(frozen=True)
class ShotPrediction:
    """What happens when the cue ball is shot along the aim (ADR-0006, output interface)."""

    aim: FloatArray
    """Unit aim direction of the cue ball."""
    paths: tuple[BallPath, ...]
    events: tuple[Event, ...]
    """Each ball's events in order: the cue ball's, then the object ball's."""
    ghost_mm: FloatArray | None
    """The cue ball's centre at its first contact."""
    object_ball: int | None
    """The first ball the cue ball reaches."""

    def events_of(self, ball: int) -> list[Event]:
        return [event for event in self.events if event.ball == ball]


def pocket_positions(table: TableSize) -> FloatArray:
    """The six pockets (playfield corners and side-rail middles) in pocket-index order.

    Counter-clockwise from the corner at the origin: 0 (0, 0), 1 the side pocket on
    y = 0, 2 (L, 0), 3 (L, W), 4 the side pocket on y = W, 5 (0, W).
    """
    length, width = table.length_mm, table.width_mm
    return np.array(
        [[0, 0], [length / 2, 0], [length, 0], [length, width], [length / 2, width], [0, width]],
        dtype=np.float64,
    )


@dataclass(frozen=True)
class _Rail:
    axis: int
    """The coordinate the cushion line fixes (0: x, 1: y)."""
    value: float
    """Where it fixes it (one ball radius inside the playfield edge)."""
    inward: float
    """+1 if the playfield lies at larger values, -1 otherwise."""
    openings: tuple[tuple[float, float, int], ...]
    """(start, end, pocket) intervals along the line without a cushion."""


def _rails(table: TableSize, pockets: PocketSizes) -> tuple[_Rail, ...]:
    length, width, radius = table.length_mm, table.width_mm, BALL_RADIUS_MM
    corner = pockets.corner_opening_mm
    side = pockets.side_mouth_mm / 2
    middle = length / 2
    near = ((0, corner, 0), (middle - side, middle + side, 1), (length - corner, length, 2))
    far = ((length - corner, length, 3), (middle - side, middle + side, 4), (0, corner, 5))
    return (
        _Rail(1, radius, 1.0, near),
        _Rail(0, length - radius, -1.0, ((0, corner, 2), (width - corner, width, 3))),
        _Rail(1, width - radius, -1.0, far),
        _Rail(0, radius, 1.0, ((width - corner, width, 5), (0, corner, 0))),
    )


@dataclass
class _Leg:
    """A ball moving in a straight line from ``start`` until its next event."""

    ball: int
    start: FloatArray
    direction: FloatArray
    points: list[FloatArray] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)


def _ball_hit(
    start: FloatArray, direction: FloatArray, centres: FloatArray
) -> tuple[float, int] | None:
    """Distance travelled to the first ball reached, and its index into ``centres``."""
    if len(centres) == 0:
        return None
    offset = centres - start
    along = offset @ direction
    clearance = along**2 - (np.einsum("ij,ij->i", offset, offset) - BALL_DIAMETER_MM**2)
    reachable = (along > 0) & (clearance >= 0)
    if not reachable.any():
        return None
    distance = np.where(reachable, along - np.sqrt(np.maximum(clearance, 0.0)), np.inf)
    index = int(np.argmin(distance))
    return max(float(distance[index]), 0.0), index


def _cushion_hit(
    start: FloatArray, direction: FloatArray, rails: tuple[_Rail, ...]
) -> tuple[float, _Rail]:
    """Distance travelled to the first cushion line the ball moves towards, and the line."""
    best: tuple[float, _Rail] | None = None
    for rail in rails:
        speed = direction[rail.axis] * rail.inward
        if speed >= -_EPS:  # moving along or away from this line
            continue
        distance = max((rail.value - start[rail.axis]) / direction[rail.axis], 0.0)
        if best is None or distance < best[0]:
            best = (distance, rail)
    if best is None:
        msg = "a direction must have a non-zero component"
        raise ValueError(msg)
    return best


def _pocket_at(rail: _Rail, point: FloatArray) -> int | None:
    along = point[1 - rail.axis]
    for start, end, pocket in rail.openings:
        if start <= along <= end:
            return pocket
    return None


def _extend(points: list[FloatArray], point: FloatArray) -> None:
    """Add a point to a polyline unless the ball did not move (it started touching)."""
    if float(np.hypot(*(point - points[-1]))) > _EPS:
        points.append(point)


@dataclass(frozen=True)
class _Ending:
    """How a leg ended: at a ball (index into the obstacles), or ``None`` otherwise."""

    ball_index: int | None
    position: FloatArray


def _run_leg(
    leg: _Leg,
    obstacles: FloatArray,
    obstacle_ids: list[int],
    rails: tuple[_Rail, ...],
    max_cushions: int,
) -> _Ending:
    """Move the leg's ball until it reaches a ball, a pocket or its last cushion."""
    position, direction = leg.start.copy(), leg.direction.copy()
    leg.points.append(position.copy())
    cushions = 0
    while True:
        ball = _ball_hit(position, direction, obstacles)
        cushion_distance, rail = _cushion_hit(position, direction, rails)
        if ball is not None and ball[0] <= cushion_distance:
            position = position + ball[0] * direction
            _extend(leg.points, position)
            leg.events.append(Event(EventKind.CONTACT, leg.ball, position, obstacle_ids[ball[1]]))
            return _Ending(ball[1], position)
        position = position + cushion_distance * direction
        position[rail.axis] = rail.value
        _extend(leg.points, position.copy())
        pocket = _pocket_at(rail, position)
        if pocket is not None:
            leg.events.append(Event(EventKind.POCKET, leg.ball, position.copy(), pocket))
            return _Ending(None, position)
        leg.events.append(Event(EventKind.CUSHION, leg.ball, position.copy()))
        cushions += 1
        if cushions >= max_cushions:
            return _Ending(None, position)
        direction = direction.copy()
        direction[rail.axis] = -direction[rail.axis]


def _unit(vector: FloatArray) -> FloatArray:
    norm = float(np.hypot(*vector))
    if norm < _EPS:
        msg = "the aim direction must not be zero"
        raise ValueError(msg)
    return np.asarray(vector / norm, dtype=np.float64)


@dataclass(frozen=True)
class _Shot:
    table: TableSize
    pockets: PocketSizes
    cue_id: int
    max_cushions: int


def _cast(
    shot: _Shot, cue_mm: FloatArray, aim: FloatArray, balls: Mapping[int, FloatArray]
) -> ShotPrediction:
    """One prediction for an exact aim, without confidence."""
    rails = _rails(shot.table, shot.pockets)
    ids = list(balls)
    centres = np.array([balls[i] for i in ids], dtype=np.float64).reshape(-1, 2)
    cue = _Leg(shot.cue_id, np.asarray(cue_mm, dtype=np.float64), aim)
    ending = _run_leg(cue, centres, ids, rails, shot.max_cushions)
    if ending.ball_index is None:
        if not cue.events or cue.events[-1].kind is not EventKind.POCKET:
            cue.events.append(Event(EventKind.MISS, shot.cue_id, ending.position))
        path = BallPath(shot.cue_id, np.array(cue.points), is_cue=True)
        return ShotPrediction(aim, (path,), tuple(cue.events), None, None)

    ghost = ending.position
    object_id = ids[ending.ball_index]
    line_of_centres = _unit(centres[ending.ball_index] - ghost)
    others = np.delete(centres, ending.ball_index, axis=0)
    other_ids = [i for i in ids if i != object_id]
    tangent = aim - (aim @ line_of_centres) * line_of_centres
    rolls_on = float(np.hypot(*tangent)) >= FULL_HIT_SIN
    struck = _Leg(object_id, centres[ending.ball_index].copy(), line_of_centres)
    if rolls_on:
        _run_leg(struck, others, other_ids, rails, shot.max_cushions)
        after = _Leg(shot.cue_id, ghost, _unit(tangent))
        _run_leg(after, others, other_ids, rails, shot.max_cushions)
        for point in after.points[1:]:
            _extend(cue.points, point)
        cue.events.extend(after.events)
    else:  # the cue ball stays at the contact, where the object ball may come back to it
        _run_leg(struck, np.vstack([others, ghost]), [*other_ids, shot.cue_id], rails,
                 shot.max_cushions)  # fmt: skip
    paths = (
        BallPath(shot.cue_id, np.array(cue.points), is_cue=True),
        BallPath(object_id, np.array(struck.points), is_cue=False),
    )
    return ShotPrediction(aim, paths, tuple(cue.events + struck.events), ghost, object_id)


def _key(event: Event, index: int) -> tuple[int, int, EventKind, int | None]:
    return event.ball, index, event.kind, event.other


def _keys(prediction: ShotPrediction) -> set[tuple[int, int, EventKind, int | None]]:
    keys = set()
    for path in prediction.paths:
        for index, event in enumerate(prediction.events_of(path.ball)):
            keys.add(_key(event, index))
    return keys


def rotate(direction: FloatArray, degrees: float) -> FloatArray:
    """The direction turned by ``degrees`` (from +x towards +y)."""
    angle = math.radians(degrees)
    cos, sin = math.cos(angle), math.sin(angle)
    return np.array(
        [cos * direction[0] - sin * direction[1], sin * direction[0] + cos * direction[1]],
        dtype=np.float64,
    )


def predict_shot(  # noqa: PLR0913 - the shot's inputs and two tuning knobs
    table: TableSize,
    cue_mm: FloatArray,
    aim: FloatArray,
    balls: Mapping[int, FloatArray],
    *,
    cue_id: int = 0,
    max_cushions: int = MAX_CUSHIONS,
    pockets: PocketSizes | None = None,
) -> ShotPrediction:
    """Predict the shot of the cue ball at ``cue_mm`` along ``aim``.

    ``balls`` maps the other balls' IDs to their centres. Each event's confidence is the
    share of aims within ±``CONFIDENCE_SPREAD_DEG`` that predict the same event at the
    same place in that ball's sequence.
    """
    shot = _Shot(table, pockets or PocketSizes(), cue_id, max_cushions)
    direction = _unit(np.asarray(aim, dtype=np.float64))
    prediction = _cast(shot, cue_mm, direction, balls)
    spread = np.linspace(-CONFIDENCE_SPREAD_DEG, CONFIDENCE_SPREAD_DEG, CONFIDENCE_AIMS)
    agreeing = [_keys(_cast(shot, cue_mm, rotate(direction, angle), balls)) for angle in spread]
    events = []
    for path in prediction.paths:
        for index, event in enumerate(prediction.events_of(path.ball)):
            key = _key(event, index)
            share = sum(key in keys for keys in agreeing) / len(agreeing)
            events.append(replace(event, confidence=share))
    return replace(prediction, events=tuple(events))
