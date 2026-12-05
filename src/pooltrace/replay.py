"""Replaying recorded clips through the live pipeline and scoring shots (ADR-0008).

Each frame goes through ball detection, tracking, the cue, the shot phases, the
prediction and the drawing of the live view, exactly as ``pooltrace run`` does, without
windows. Per labelled shot the report compares:

* when the shot phase started with the stroke;
* the cue's aim (the last aim before the shot phase) with where the cue ball went;
* the predicted first object ball with the labelled one, and its predicted direction;
* whether the cue ball's track survived from the stroke to the first contact.

It also lists shot phases that no stroke explains, and the time per frame.
"""

from __future__ import annotations

import itertools
import json
import math
import statistics
import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import numpy as np

from pooltrace import calibration as calib
from pooltrace.aim import ManualAim
from pooltrace.intrinsics import Intrinsics
from pooltrace.live import add_shot_overlay, render_live_views
from pooltrace.outline import detect_playfield
from pooltrace.physics import EventKind
from pooltrace.shot import Phase, ShotFollower, shot_overlay
from pooltrace.simulation import MAX_SPEED_MM_S, MIN_SPEED_MM_S, ShotSettings
from pooltrace.table import size_by_name
from pooltrace.tracking import BallFollower

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from pooltrace.calibration import Calibration
    from pooltrace.physics import ShotPrediction
    from pooltrace.shot import Predictor
    from pooltrace.simulation import Simulator
    from pooltrace.types import FloatArray, Image

SHOT_MATCH_S = 0.5
"""A shot phase starting this close to a labelled stroke belongs to it."""
CONTACT_MATCH_MM = 40.0
"""A predicted object ball this close to the labelled one's spot is the same ball."""
AIM_LOOKBACK_S = 1.5
"""How far before the shot phase an aim may be to count as the aim for the shot."""


@dataclass(frozen=True)
class ShotLabel:
    """One labelled stroke (see ``tests/data/m1-shots.json`` for how they are measured)."""

    clip: str
    stroke_s: float
    cue_ball_mm: FloatArray
    cue_travel_deg: float | None
    first_contact_mm: FloatArray | None
    contact_s: float | None
    object_deg: float | None


@dataclass(frozen=True)
class Labels:
    shots: list[ShotLabel]
    no_shot: list[tuple[str, float]]
    """(clip, time) where play paused but nothing was struck."""
    assumed_fov_deg: float
    table: str


def load_labels(path: Path) -> Labels:
    """Read a shot labels file."""
    data = json.loads(path.read_text())

    def point(value: Any) -> FloatArray | None:
        return None if value is None else np.array(value, dtype=np.float64)

    shots = [
        ShotLabel(
            clip=item["clip"],
            stroke_s=float(item["stroke_s"]),
            cue_ball_mm=np.array(item["cue_ball_mm"], dtype=np.float64),
            cue_travel_deg=item.get("cue_travel_deg"),
            first_contact_mm=point(item.get("first_contact_mm")),
            contact_s=item.get("contact_s"),
            object_deg=item.get("object_deg"),
        )
        for item in data["shots"]
    ]
    no_shot = [(item["clip"], float(item["time_s"])) for item in data.get("no_shot", [])]
    calibration = data["calibration"]
    return Labels(
        shots, no_shot, float(calibration["assumed_horizontal_fov_deg"]), calibration["table"]
    )


@dataclass(frozen=True)
class FrameRecord:
    """What the pipeline made of one frame."""

    time_s: float
    phase: Phase
    seconds: float
    """Processing time for the frame (not counting decoding)."""
    aim_deg: float | None = None
    locked: bool = False
    object_ball: int | None = None
    object_mm: FloatArray | None = None
    object_deg: float | None = None
    cue_id: int | None = None
    cue_mm: FloatArray | None = None
    """The tracked cue ball (the snapshot's cue ball id) in this frame, if reported."""
    elevation_deg: float | None = None
    settled: tuple[tuple[int, FloatArray, bool], ...] = ()
    """The settled positions the shot phases use (id, position, is cue ball); empty
    while waiting or during a shot."""
    seen: tuple[tuple[int, FloatArray], ...] = ()
    """Every track seen in this frame (id, position)."""


def assumed_calibration(frame: Image, fov_deg: float, table: str) -> Calibration:
    """Calibration from a clip's first frame, for a camera with no intrinsics file: the
    table outline is detected and the lens is assumed ideal with the given horizontal
    field of view (as in the real-frame tests)."""
    height, width = frame.shape[:2]
    focal = (width / 2) / math.tan(math.radians(fov_deg / 2))
    matrix = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1.0]])
    intrinsics = Intrinsics(matrix, np.zeros(5), (width, height), rms_error=0.0)
    detection = detect_playfield(frame)
    if detection.corners is None:
        msg = f"no table outline in the first frame: {detection.reason}"
        raise ValueError(msg)
    return calib.build_calibration(
        detection.corners, intrinsics, size_by_name(table), calib.CornerSource.AUTO
    )


def replay(
    frames: Iterable[Image],
    calibration: Calibration,
    fps: float,
    *,
    elevation_deg: float,
    predictor: Predictor | None = None,
) -> list[FrameRecord]:
    """Run the live pipeline over the frames; return a record per frame."""
    balls = BallFollower(calibration)
    shots = ShotFollower(calibration, elevation_deg)
    manual = ManualAim()
    records = []
    cue_id: int | None = None
    for index, frame in enumerate(frames):
        timestamp = index / fps
        start = time.perf_counter()
        state = balls.update(frame, timestamp)
        view = shots.update(frame, state, timestamp)
        overlay = shot_overlay(view, manual, calibration.table, predictor)
        add_shot_overlay(render_live_views(frame, calibration, state=state), calibration, overlay)
        seconds = time.perf_counter() - start
        snapshot_cue = next((ball for ball in view.balls if ball.is_cue), None)
        if snapshot_cue is not None:
            cue_id = snapshot_cue.id
        tracked = next((ball for ball in state.balls if ball.id == cue_id), None)
        record = FrameRecord(
            time_s=timestamp,
            phase=view.phase,
            seconds=seconds,
            cue_id=cue_id,
            cue_mm=None if tracked is None else tracked.position_mm,
        )
        if view.cue_aim is not None:
            prediction = overlay.prediction
            object_mm = object_deg = None
            if prediction is not None and prediction.object_ball is not None:
                object_mm = next(
                    b.position_mm for b in view.balls if b.id == prediction.object_ball
                )
                path = next(
                    p.points_mm for p in prediction.paths if p.ball == prediction.object_ball
                )
                if len(path) > 1:
                    object_deg = _bearing(path[1] - path[0])
            record = FrameRecord(
                time_s=timestamp,
                phase=view.phase,
                seconds=seconds,
                aim_deg=_bearing(view.cue_aim.aim),
                locked=view.cue_aim.locked,
                object_ball=None if prediction is None else prediction.object_ball,
                object_mm=object_mm,
                object_deg=object_deg,
                cue_id=cue_id,
                cue_mm=record.cue_mm,
                elevation_deg=view.cue_aim.elevation_deg,
            )
        snapshot = tuple((ball.id, ball.position_mm, ball.is_cue) for ball in view.balls)
        seen = tuple((ball.id, ball.position_mm) for ball in state.balls if ball.visible)
        records.append(replace(record, settled=snapshot, seen=seen))
    return records


def _bearing(vector: FloatArray) -> float:
    return math.degrees(math.atan2(float(vector[1]), float(vector[0])))


def _angle_error(got: float, want: float) -> float:
    return (got - want + 180.0) % 360.0 - 180.0


def shot_starts(records: list[FrameRecord]) -> list[float]:
    """Times at which a shot phase began."""
    starts = []
    for previous, current in itertools.pairwise(records):
        if current.phase is Phase.SHOT and previous.phase is not Phase.SHOT:
            starts.append(current.time_s)
    return starts


@dataclass(frozen=True)
class ShotScore:
    """How the pipeline did on one labelled shot."""

    label: ShotLabel
    shot_start_s: float | None
    aim_deg: float | None
    aim_locked: bool
    elevation_deg: float | None
    aim_error_deg: float | None
    contact_correct: bool | None
    """None when the label has no first contact or there was no prediction."""
    object_error_deg: float | None
    cue_track_kept: bool | None
    """None when the label has no contact time."""


@dataclass
class ClipScore:
    clip: str
    shots: list[ShotScore] = field(default_factory=list)
    false_shot_starts: list[float] = field(default_factory=list)
    frame_ms: list[float] = field(default_factory=list)


def score_clip(clip: str, records: list[FrameRecord], labels: Labels) -> ClipScore:
    """Score one clip's records against its labelled shots."""
    result = ClipScore(clip, frame_ms=[record.seconds * 1000.0 for record in records])
    starts = shot_starts(records)
    shots = [shot for shot in labels.shots if shot.clip == clip]
    explained = set()
    for shot in shots:
        start = min(
            (s for s in starts if abs(s - shot.stroke_s) <= SHOT_MATCH_S),
            key=lambda s: abs(s - shot.stroke_s),
            default=None,
        )
        if start is not None:
            explained.add(start)
        result.shots.append(_score_shot(shot, start, records))
    result.false_shot_starts = [s for s in starts if s not in explained]
    return result


def _score_shot(shot: ShotLabel, start: float | None, records: list[FrameRecord]) -> ShotScore:
    end = start if start is not None else shot.stroke_s
    aiming = [
        record
        for record in records
        if end - AIM_LOOKBACK_S <= record.time_s < end and record.aim_deg is not None
    ]
    last = aiming[-1] if aiming else None
    aim_error = None
    if last is not None and last.aim_deg is not None and shot.cue_travel_deg is not None:
        aim_error = _angle_error(last.aim_deg, shot.cue_travel_deg)
    contact = None
    if last is not None and shot.first_contact_mm is not None:
        contact = last.object_mm is not None and bool(
            float(np.hypot(*(last.object_mm - shot.first_contact_mm))) <= CONTACT_MATCH_MM
        )
    object_error = None
    if contact and last is not None and last.object_deg is not None and shot.object_deg is not None:
        object_error = _angle_error(last.object_deg, shot.object_deg)
    return ShotScore(
        label=shot,
        shot_start_s=start,
        aim_deg=None if last is None else last.aim_deg,
        aim_locked=last is not None and last.locked,
        elevation_deg=None if last is None else last.elevation_deg,
        aim_error_deg=aim_error,
        contact_correct=contact,
        object_error_deg=object_error,
        cue_track_kept=_cue_track_kept(shot, records),
    )


def _cue_track_kept(shot: ShotLabel, records: list[FrameRecord]) -> bool | None:
    """Whether the cue ball's track was reported from the stroke to the first contact and
    had followed the ball at least half way to the contact."""
    if shot.contact_s is None or shot.first_contact_mm is None:
        return None
    before = [r for r in records if r.time_s < shot.stroke_s and r.cue_id is not None]
    if not before:
        return False
    cue_id = before[-1].cue_id
    during = [r for r in records if shot.stroke_s <= r.time_s <= shot.contact_s]
    if not during or any(r.cue_id != cue_id or r.cue_mm is None for r in during):
        return False
    last = during[-1].cue_mm
    assert last is not None  # noqa: S101 - checked above
    travelled = float(np.hypot(*(last - shot.cue_ball_mm)))
    gap = float(np.hypot(*(shot.first_contact_mm - shot.cue_ball_mm)))
    return travelled >= 0.5 * gap


def format_report(scores: list[ClipScore]) -> str:
    """A plain-text report of the clip scores and their totals."""
    lines = []
    all_ms: list[float] = []
    totals = _Totals()
    for clip in scores:
        all_ms += clip.frame_ms
        median = statistics.median(clip.frame_ms) if clip.frame_ms else float("nan")
        lines.append(f"{clip.clip}: {len(clip.frame_ms)} frames, median {median:.0f} ms per frame")
        for shot in clip.shots:
            totals.shots += 1
            label = shot.label
            if shot.shot_start_s is None:
                timing = "no shot phase"
            else:
                totals.found += 1
                timing = f"shot phase {shot.shot_start_s - label.stroke_s:+.2f} s"
            parts = [f"  stroke {label.stroke_s:.2f} s: {timing}"]
            if shot.aim_error_deg is not None:
                totals.aims.append(abs(shot.aim_error_deg))
                lock = "locked" if shot.aim_locked else "not locked"
                elevation = (
                    f", elevation {shot.elevation_deg:.1f} deg" if shot.elevation_deg else ""
                )
                parts.append(f"aim error {shot.aim_error_deg:+.1f} deg ({lock}{elevation})")
            elif label.cue_travel_deg is not None:
                parts.append("no cue aim")
            if shot.contact_correct is not None:
                totals.contacts.append(shot.contact_correct)
                parts.append("first contact " + ("right" if shot.contact_correct else "WRONG"))
            if shot.object_error_deg is not None:
                totals.objects.append(abs(shot.object_error_deg))
                parts.append(f"object direction error {shot.object_error_deg:+.1f} deg")
            if shot.cue_track_kept is not None:
                totals.kept.append(shot.cue_track_kept)
                parts.append("cue track " + ("kept" if shot.cue_track_kept else "LOST"))
            lines.append("; ".join(parts))
        lines.extend(
            f"  FALSE shot phase at {start:.2f} s (no stroke)" for start in clip.false_shot_starts
        )
    lines.append(_totals(totals, all_ms, sum(len(c.false_shot_starts) for c in scores)))
    return "\n".join(lines)


@dataclass
class _Totals:
    shots: int = 0
    found: int = 0
    aims: list[float] = field(default_factory=list)
    contacts: list[bool] = field(default_factory=list)
    objects: list[float] = field(default_factory=list)
    kept: list[bool] = field(default_factory=list)


def _totals(totals: _Totals, all_ms: list[float], false_shots: int) -> str:
    def mean(values: list[float]) -> str:
        return f"{statistics.mean(values):.2f}" if values else "n/a"

    def count(values: list[bool]) -> str:
        return f"{sum(values)}/{len(values)}"

    median = statistics.median(all_ms) if all_ms else float("nan")
    return (
        f"total: shot phases {totals.found}/{totals.shots}, false shot phases "
        f"{false_shots}, mean |aim error| {mean(totals.aims)} deg over "
        f"{len(totals.aims)} shots, first contact right {count(totals.contacts)}, mean "
        f"|object direction error| {mean(totals.objects)} deg, cue track kept "
        f"{count(totals.kept)}, median {median:.0f} ms per frame "
        f"({1000.0 / median if median else 0:.1f} fps)"
    )


OBJECT_TRACK_S = 0.3
"""The first object ball's track is compared with its predicted path this long after
the contact."""
COMPARE_SPEED_S = 0.25
"""The cue ball's speed is measured over at most this long after the stroke."""
MIN_SPEED_POINTS = 2


@dataclass(frozen=True)
class PhysicalScore:
    """The physical model against one real shot (ADR-0009)."""

    label: ShotLabel
    speed_mm_s: float | None
    """The cue ball's measured speed just after the stroke."""
    path_error_mm: float | None
    """Mean distance of the tracked cue ball from the predicted path, up to the contact."""
    stop_error_mm: float | None
    """Distance between the predicted and the actual resting place of the cue ball."""
    note: str = ""
    object_path_error_mm: float | None = None
    """Mean distance of the tracked first object ball from its predicted path, over
    ``OBJECT_TRACK_S`` after the contact."""
    object_stop_error_mm: float | None = None
    """Distance between the predicted and the actual resting place of that ball."""
    object_note: str = ""


def compare_physics(
    clip: str, records: list[FrameRecord], labels: Labels, simulator: Simulator
) -> list[PhysicalScore]:
    """Simulate each labelled shot with its measured speed and labelled direction (a
    centre-ball hit) and compare the cue ball's path and resting place with the tracks."""
    return [_compare_shot(shot, records, simulator) for shot in labels.shots if shot.clip == clip]


def _compare_shot(
    shot: ShotLabel, records: list[FrameRecord], simulator: Simulator
) -> PhysicalScore:
    before = [r for r in records if r.time_s < shot.stroke_s and r.settled]
    if not before or shot.cue_travel_deg is None:
        return PhysicalScore(shot, None, None, None, "no settled table or no direction")
    settled = before[-1].settled
    cue = next(((i, p) for i, p, is_cue in settled if is_cue), None)
    if cue is None:
        return PhysicalScore(shot, None, None, None, "no cue ball before the stroke")
    cue_id, cue_mm = cue
    end = min(shot.stroke_s + COMPARE_SPEED_S, shot.contact_s or float("inf"))
    track = _cue_track(records, cue_id, shot.stroke_s, end)
    if len(track) < MIN_SPEED_POINTS:
        return PhysicalScore(shot, None, None, None, "cue ball not tracked after the stroke")
    times = np.array([t for t, _ in track])
    distances = np.array([float(np.hypot(*(p - cue_mm))) for _, p in track])
    speed = float(np.polyfit(times, distances, 1)[0])
    angle = math.radians(shot.cue_travel_deg)
    others = {i: p for i, p, is_cue in settled if not is_cue}
    prediction = simulator.predict(
        cue_mm, np.array([math.cos(angle), math.sin(angle)]), others,
        ShotSettings(speed_mm_s=min(max(speed, MIN_SPEED_MM_S), MAX_SPEED_MM_S)), cue_id=cue_id,
    )  # fmt: skip
    path = next(p.points_mm for p in prediction.paths if p.is_cue)
    until = shot.contact_s or end
    tracked = [p for _, p in _cue_track(records, cue_id, shot.stroke_s, until)]
    path_error = float(np.mean([_distance_to_polyline(p, path) for p in tracked]))
    stop_error, note = _stop_error(shot, records, prediction, cue_id)
    object_path, object_stop, object_note = _compare_object(shot, records, prediction, settled)
    return PhysicalScore(
        shot, speed, path_error, stop_error, note, object_path, object_stop, object_note
    )


def _compare_object(
    shot: ShotLabel,
    records: list[FrameRecord],
    prediction: ShotPrediction,
    settled: tuple[tuple[int, FloatArray, bool], ...],
) -> tuple[float | None, float | None, str]:
    """The labelled first object ball's tracked path and resting place against the
    prediction, when the prediction hits that ball."""
    if shot.first_contact_mm is None or shot.contact_s is None:
        return None, None, "no labelled first contact"
    labelled = shot.first_contact_mm
    candidates = [(i, p) for i, p, is_cue in settled if not is_cue]
    near = min(candidates, key=lambda item: float(np.hypot(*(item[1] - labelled))), default=None)
    if near is None or float(np.hypot(*(near[1] - labelled))) > CONTACT_MATCH_MM:
        return None, None, "the labelled ball is not on the settled table"
    object_id = near[0]
    if prediction.object_ball != object_id:
        return None, None, "the prediction hits another ball first"
    path = next(p.points_mm for p in prediction.paths if p.ball == object_id)
    end = shot.contact_s + OBJECT_TRACK_S
    tracked = [
        position
        for r in records
        if shot.contact_s <= r.time_s <= end
        for ball, position in r.seen
        if ball == object_id
    ]
    path_error = (
        float(np.mean([_distance_to_polyline(p, path) for p in tracked])) if tracked else None
    )
    stop_error, note = _object_stop(shot, records, prediction, object_id)
    return path_error, stop_error, note


def _object_stop(
    shot: ShotLabel, records: list[FrameRecord], prediction: ShotPrediction, object_id: int
) -> tuple[float | None, str]:
    """Predicted against actual resting place of the first object ball, or why not."""
    predicted = next(
        (
            e.position_mm
            for e in prediction.events
            if e.ball == object_id and e.kind is EventKind.STOP
        ),
        None,
    )
    if predicted is None:
        return None, "potted in the prediction"
    after = [r for r in records if r.time_s > shot.stroke_s + 0.5 and r.settled]
    if not after:
        return None, "the clip ends before the table settles"
    actual = next((p for i, p, _ in after[0].settled if i == object_id), None)
    if actual is None:
        return None, "not found once the table settled"
    return float(np.hypot(*(predicted - actual))), ""


def _cue_track(
    records: list[FrameRecord], cue_id: int, start: float, end: float
) -> list[tuple[float, FloatArray]]:
    """The cue ball's tracked positions from ``start`` to ``end`` seconds, with times."""
    return [
        (r.time_s, r.cue_mm)
        for r in records
        if start <= r.time_s <= end and r.cue_mm is not None and r.cue_id == cue_id
    ]


def _stop_error(
    shot: ShotLabel, records: list[FrameRecord], prediction: ShotPrediction, cue_id: int
) -> tuple[float | None, str]:
    """Predicted against actual resting place of the cue ball (the next settled table),
    or why they cannot be compared."""
    predicted = next(
        (e.position_mm for e in prediction.events if e.ball == cue_id and e.kind is EventKind.STOP),
        None,
    )
    if predicted is None:
        return None, "the prediction pots the cue ball"
    after = [r for r in records if r.time_s > shot.stroke_s + 0.5 and r.settled]
    if not after:
        return None, "the clip ends before the table settles"
    actual = next((p for _, p, is_cue in after[0].settled if is_cue), None)
    if actual is None:
        return None, "no cue ball on the table once it settled"
    return float(np.hypot(*(predicted - actual))), ""


def _distance_to_polyline(point: FloatArray, polyline: FloatArray) -> float:
    starts, ends = polyline[:-1], polyline[1:]
    along = ends - starts
    lengths = np.maximum(np.einsum("ij,ij->i", along, along), 1e-9)
    share = np.clip(np.einsum("ij,ij->i", point - starts, along) / lengths, 0.0, 1.0)
    nearest = starts + share[:, None] * along
    return float(np.min(np.hypot(*(nearest - point).T)))


def _object_text(score: PhysicalScore, paths: list[float], stops: list[float]) -> str:
    parts = []
    if score.object_path_error_mm is not None:
        paths.append(score.object_path_error_mm)
        parts.append(f"path error {score.object_path_error_mm:.0f} mm")
    if score.object_stop_error_mm is not None:
        stops.append(score.object_stop_error_mm)
        parts.append(f"stop error {score.object_stop_error_mm:.0f} mm")
    if score.object_note:
        parts.append(score.object_note)
    return "; ".join(parts) or "n/a"


def format_physics(scores: list[PhysicalScore]) -> str:
    """A plain-text report of the physical comparison."""
    lines = ["physical model (measured speed, labelled direction, centre-ball hit):"]
    paths: list[float] = []
    stops: list[float] = []
    object_paths: list[float] = []
    object_stops: list[float] = []
    for score in scores:
        label = f"  {score.label.clip} stroke {score.label.stroke_s:.2f} s: "
        if score.speed_mm_s is None:
            lines.append(label + score.note)
            continue
        parts = [f"speed {score.speed_mm_s / 1000:.2f} m/s"]
        if score.path_error_mm is not None:
            paths.append(score.path_error_mm)
            parts.append(f"path error {score.path_error_mm:.0f} mm")
        if score.stop_error_mm is not None:
            stops.append(score.stop_error_mm)
            parts.append(f"cue-ball stop error {score.stop_error_mm:.0f} mm")
        else:
            parts.append(f"no stop to compare: {score.note}")
        lines.append(label + "; ".join(parts))
        lines.append("    first object ball: " + _object_text(score, object_paths, object_stops))

    def median(values: list[float]) -> str:
        return f"{statistics.median(values):.0f} mm" if values else "n/a"

    lines.append(
        f"physical total: {len(paths)} shots with a measured speed, median path error "
        f"{median(paths)}, median cue-ball stop error {median(stops)} over {len(stops)} shots; "
        f"first object ball: median path error {median(object_paths)} over "
        f"{len(object_paths)} shots, median stop error {median(object_stops)} over "
        f"{len(object_stops)} shots"
    )
    return "\n".join(lines)
