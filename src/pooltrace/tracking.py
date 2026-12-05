"""Ball tracks with stable IDs and smoothing, and the table-settled state (ADR-0005).

Each track runs a constant-velocity alpha-beta filter in table millimetres.
Detections are matched to the tracks' predicted positions, closest pairs first,
within a gate that allows for the fastest ball. New detections become tracks once
seen in a few frames; tracks that go missing are coasted for a few frames, then
dropped (a pocketed ball, or one hidden by a player).

The table is settled when no reported track has moved over the last ``SETTLE_HOLD_S``
(it drifted less than ``SETTLE_MM`` and strayed less than ``SETTLE_SPREAD_MM``, which
tolerates the jitter of a resting ball) and no track has appeared or disappeared in
that time.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

from pooltrace.balls import BallDetector
from pooltrace.motion import StreakFinder, merge_blurred
from pooltrace.table import BALL_RADIUS_MM

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pooltrace.balls import Ball
    from pooltrace.calibration import Calibration
    from pooltrace.types import FloatArray, Image

ALPHA = 0.4
"""Position gain: how far a track moves towards a matched detection."""
BETA = 0.1
"""Velocity gain."""
MANOEUVRE_MM = 15.0
"""A residual larger than this (a collision, a cushion, a ball stopping) is followed
with ``MANOEUVRE_ALPHA`` and ``MANOEUVRE_BETA`` instead of the smoothing gains."""
MANOEUVRE_ALPHA = 0.9
MANOEUVRE_BETA = 0.6
REACQUIRE_MM = 2 * BALL_RADIUS_MM
"""A ball at rest that was not seen in the last frame is matched only this close to where
it was: it cannot have moved while hidden, so a far detection belongs to something else
(ADR-0008)."""
CUE_GRACE_FRAMES = 2
REST_SPEED_MM_S = 100.0
"""Below this speed a track is at rest."""
STREAK_SPEED_MM_S = 200.0
"""Tracks moving at least this fast may take a motion streak as their measurement."""
GATE_MIN_MM = 80.0
"""Distance between a prediction and a detection that always matches."""
MAX_SPEED_MM_S = 5000.0
"""Fastest a ball is expected to move; the gate grows by the distance it covers in a
frame."""
CONFIRM_FRAMES = 3
"""Frames a new ball must be seen in before it is reported."""
MAX_MISSED_FRAMES = 10
"""Frames a ball may go unseen before its track is dropped."""
COAST_DAMPING = 0.7
"""Velocity factor per unseen frame, so a coasting track slows down."""
SETTLE_MM = 5.0
"""Largest drift of a track over the hold time (mean of its first third against mean of
its last third) for the table to be settled."""
SETTLE_SPREAD_MM = 10.0
"""Largest distance of any position in the hold time from the track's median, which
catches a ball that moves and stops within the window."""
SETTLE_HOLD_S = 0.5


@dataclass(frozen=True)
class TrackedBall:
    """A reported ball track."""

    id: int
    position_mm: FloatArray
    velocity_mm_s: FloatArray
    is_cue: bool
    visible: bool
    """Whether the ball was detected in the latest frame (otherwise it is coasting)."""


@dataclass
class _Track:
    id: int
    position: FloatArray
    velocity: FloatArray = field(default_factory=lambda: np.zeros(2))
    hits: int = 1
    missed: int = 0
    cue_votes: int = 0

    @property
    def confirmed(self) -> bool:
        return self.hits >= CONFIRM_FRAMES

    @property
    def is_cue(self) -> bool:
        return 2 * self.cue_votes > self.hits


class BallTracker:
    """Turns per-frame ball detections into tracks with stable IDs."""

    def __init__(self) -> None:
        self._tracks: list[_Track] = []
        self._next_id = 1
        self._time: float | None = None

    def update(
        self, balls: Sequence[Ball], timestamp: float, streaks: Sequence[FloatArray] = ()
    ) -> list[TrackedBall]:
        """Add one frame's detections (taken at ``timestamp`` seconds); return the tracks.

        ``streaks`` are motion-blob centroids (table mm) that moving tracks without a
        detection may take as their measurement (ADR-0008).
        """
        dt = 0.0 if self._time is None else max(timestamp - self._time, 0.0)
        self._time = timestamp
        predicted = [track.position + track.velocity * dt for track in self._tracks]
        gate = GATE_MIN_MM + MAX_SPEED_MM_S * dt
        gates = [REACQUIRE_MM if _held_in_place(track) else gate for track in self._tracks]
        # Established tracks choose first, so a blurred ball's duplicate detection cannot
        # start a new track that then takes the ball over.
        pairs = sorted(
            (
                not self._tracks[track_index].confirmed,
                float(np.hypot(*(ball.position_mm - prediction))),
                track_index,
                ball_index,
            )
            for track_index, prediction in enumerate(predicted)
            for ball_index, ball in enumerate(balls)
        )
        matched_tracks: set[int] = set()
        matched_balls: set[int] = set()
        for _, distance, track_index, ball_index in pairs:
            if distance > gates[track_index]:
                continue
            if track_index in matched_tracks or ball_index in matched_balls:
                continue
            matched_tracks.add(track_index)
            matched_balls.add(ball_index)
            self._correct(
                self._tracks[track_index], predicted[track_index], balls[ball_index].position_mm,
                dt, cue=balls[ball_index].is_cue,
            )  # fmt: skip
        self._use_streaks(streaks, balls, predicted, matched=matched_tracks, gate=gate, dt=dt)
        visible = set()
        kept: list[_Track] = []
        for index, track in enumerate(self._tracks):
            if index in matched_tracks:
                visible.add(track.id)
                kept.append(track)
                continue
            track.position = predicted[index]
            track.velocity = track.velocity * COAST_DAMPING
            track.missed += 1
            if track.missed <= MAX_MISSED_FRAMES and (track.confirmed or track.missed <= 1):
                kept.append(track)
        for ball_index, ball in enumerate(balls):
            if ball_index not in matched_balls:
                kept.append(
                    _Track(
                        id=self._next_id,
                        position=np.array(ball.position_mm, dtype=np.float64),
                        cue_votes=int(ball.is_cue),
                    )
                )
                visible.add(self._next_id)
                self._next_id += 1
        self._tracks = kept
        return [
            TrackedBall(
                id=track.id,
                position_mm=track.position.copy(),
                velocity_mm_s=track.velocity.copy(),
                is_cue=track.is_cue,
                visible=track.id in visible,
            )
            for track in self._tracks
            if track.confirmed
        ]

    def _use_streaks(  # noqa: PLR0913 - the matching state of one update
        self,
        streaks: Sequence[FloatArray],
        balls: Sequence[Ball],
        predicted: list[FloatArray],
        *,
        matched: set[int],
        gate: float,
        dt: float,
    ) -> None:
        """Let moving tracks without a detection take the nearest streak in their gate."""
        free = [
            streak
            for streak in streaks
            if all(
                float(np.hypot(*(streak - ball.position_mm))) > 2 * BALL_RADIUS_MM for ball in balls
            )
        ]
        pairs = sorted(
            (float(np.hypot(*(streak - predicted[index]))), index, streak_index)
            for index, track in enumerate(self._tracks)
            if index not in matched and track.confirmed and _speed(track) >= STREAK_SPEED_MM_S
            for streak_index, streak in enumerate(free)
        )
        used: set[int] = set()
        for distance, index, streak_index in pairs:
            if distance > gate or index in matched or streak_index in used:
                continue
            matched.add(index)
            used.add(streak_index)
            track = self._tracks[index]
            self._correct(track, predicted[index], free[streak_index], dt, cue=track.is_cue)

    @staticmethod
    def _correct(
        track: _Track, prediction: FloatArray, position: FloatArray, dt: float, *, cue: bool
    ) -> None:
        residual = position - prediction
        alpha, beta = _gains(track.hits, float(np.hypot(*residual)))
        track.position = prediction + alpha * residual
        if dt > 0:
            track.velocity = track.velocity + beta * residual / dt
        track.hits += 1
        track.missed = 0
        track.cue_votes += int(cue)


def _held_in_place(track: _Track) -> bool:
    """Whether a hidden track is at rest, so it may only be re-acquired where it was.

    The cue ball is exempt for its first ``CUE_GRACE_FRAMES`` unseen frames: the cue tip
    often hides it just before the stroke that sends it away.
    """
    if track.missed == 0 or _speed(track) >= REST_SPEED_MM_S:
        return False
    return not (track.is_cue and track.missed <= CUE_GRACE_FRAMES)


def _speed(track: _Track) -> float:
    return float(np.hypot(*track.velocity))


def _gains(hits: int, residual_mm: float) -> tuple[float, float]:
    """Filter gains for a track's next correction.

    A young track uses the least-squares start-up gains (its second detection sets the
    velocity outright); a large residual uses the manoeuvre gains; otherwise the
    smoothing gains apply.
    """
    start_alpha = 2 * (2 * hits - 1) / (hits * (hits + 1))
    start_beta = 6 / (hits * (hits + 1))
    alpha, beta = max(ALPHA, start_alpha), max(BETA, start_beta)
    if residual_mm > MANOEUVRE_MM:
        alpha, beta = max(alpha, MANOEUVRE_ALPHA), max(beta, MANOEUVRE_BETA)
    return min(alpha, 1.0), min(beta, 1.0)


class SettleMonitor:
    """Reports whether the table has settled, from successive sets of tracks."""

    def __init__(
        self,
        hold_s: float = SETTLE_HOLD_S,
        threshold_mm: float = SETTLE_MM,
        spread_mm: float = SETTLE_SPREAD_MM,
    ) -> None:
        self.hold_s = hold_s
        self.threshold_mm = threshold_mm
        self.spread_mm = spread_mm
        self._history: deque[tuple[float, dict[int, FloatArray]]] = deque()

    def update(self, tracks: Sequence[TrackedBall], timestamp: float) -> bool:
        """Add the tracks seen at ``timestamp`` seconds; return whether the table is settled."""
        now = {track.id: track.position_mm for track in tracks}
        self._history.append((timestamp, now))
        # Keep one entry at or before the start of the hold window.
        while len(self._history) > 1 and self._history[1][0] <= timestamp - self.hold_s:
            self._history.popleft()
        start = self._history[0][0]
        if timestamp - start < self.hold_s:
            return False
        if any(positions.keys() != now.keys() for _, positions in self._history):
            return False
        third = max(1, len(self._history) // 3)
        for track_id in now:
            path = np.array([positions[track_id] for _, positions in self._history])
            drift = path[-third:].mean(axis=0) - path[:third].mean(axis=0)
            if float(np.hypot(*drift)) > self.threshold_mm:
                return False
            spread = np.hypot(*(path - np.median(path, axis=0)).T)
            if float(spread.max()) > self.spread_mm:
                return False
        return True


@dataclass(frozen=True)
class TableState:
    """The balls and whether the table has settled, after one frame."""

    balls: list[TrackedBall]
    settled: bool


class BallFollower:
    """Detection, tracking and the settled state for successive frames of one camera."""

    def __init__(self, calibration: Calibration) -> None:
        self.detector = BallDetector(calibration)
        self.tracker = BallTracker()
        self.monitor = SettleMonitor()
        self.streaks = StreakFinder(self.detector.px_per_mm, self.detector.off_bed)

    def update(self, frame: Image, timestamp: float) -> TableState:
        """Process the frame captured at ``timestamp`` seconds."""
        view = self.detector.ball_plane_view(frame)
        streaks = self.streaks.streaks(view)
        detections = merge_blurred(self.detector.detect_view(view, frame.shape), streaks)
        balls = self.tracker.update(
            detections, timestamp, [streak.centre_mm for streak in streaks if streak.blurred]
        )
        settled = self.monitor.update(balls, timestamp)
        if settled:
            self.streaks.set_background(view, [ball.position_mm for ball in balls])
        return TableState(balls=balls, settled=settled)
