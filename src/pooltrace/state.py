"""The live state of one frame, and its JSON form for clients (ADR-0011).

The engine publishes a :class:`Snapshot` for every frame it processes. Clients of
``pooltrace serve`` receive :func:`state_message`: the balls, the cue's aim, the shot
phase and the predicted shot in top-down table millimetres, with the frame number and
the capture and publish times. Clients draw it themselves, in the camera image with the
projection from ``/api/calibration/projection`` or as a top-down view.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pooltrace.overlay import ShotOverlay
    from pooltrace.physics import ShotPrediction
    from pooltrace.shot import ShotView
    from pooltrace.tracking import TableState, TrackedBall
    from pooltrace.types import FloatArray, Image

DECIMALS = 1
"""Positions are sent to a tenth of a millimetre."""


@dataclass(frozen=True)
class Snapshot:
    """One processed frame, as published by the engine."""

    frame: int
    """Frame number since the source was opened."""
    captured_s: float
    """When the frame was read (``time.monotonic``)."""
    published_s: float
    """When its result was published (``time.monotonic``)."""
    captured_epoch: float
    """When the frame was read (``time.time``), for clients."""
    image: Image
    table: TableState | None = None
    view: ShotView | None = None
    overlay: ShotOverlay | None = None
    settings: Mapping[str, Any] = field(default_factory=dict)
    """The engine's settings when the frame was processed (ADR-0013)."""
    settings_version: int = 0
    """Goes up by one with every change of the settings."""

    @property
    def latency_ms(self) -> float:
        return (self.published_s - self.captured_s) * 1000.0


def state_message(snapshot: Snapshot) -> dict[str, Any]:
    """The snapshot as a JSON-ready dict (ADR-0011, "Live state")."""
    view, overlay = snapshot.view, snapshot.overlay
    balls = view.balls if view is not None else (snapshot.table.balls if snapshot.table else [])
    message: dict[str, Any] = {
        "frame": snapshot.frame,
        "captured": snapshot.captured_epoch,
        "published": snapshot.captured_epoch + snapshot.latency_ms / 1000.0,
        "latency_ms": round(snapshot.latency_ms, 2),
        "calibrated": snapshot.table is not None,
        "phase": view.phase.value if view is not None else None,
        "settled": snapshot.table.settled if snapshot.table is not None else None,
        "balls": [_ball(ball) for ball in balls],
        "cue_aim": None,
        "aim_point_mm": None,
        "summary": None,
        "prediction": None,
        "settings": dict(snapshot.settings),
        "settings_version": snapshot.settings_version,
    }
    if view is not None and view.cue_aim is not None:
        message["cue_aim"] = {
            "direction": _point(view.cue_aim.aim, 4),
            "locked": view.cue_aim.locked,
            "elevation_deg": round(float(view.cue_aim.elevation_deg), 1),
        }
    if overlay is not None:
        message["summary"] = overlay.text
        message["aim_point_mm"] = _point(overlay.aim_mm) if overlay.aim_mm is not None else None
        if overlay.prediction is not None:
            message["prediction"] = prediction_message(overlay.prediction)
            message["prediction"]["dimmed"] = overlay.dimmed
    return message


def prediction_message(prediction: ShotPrediction) -> dict[str, Any]:
    return {
        "aim": _point(prediction.aim, 4),
        "object_ball": prediction.object_ball,
        "ghost_mm": _point(prediction.ghost_mm) if prediction.ghost_mm is not None else None,
        "paths": [
            {
                "ball": path.ball,
                "cue": path.is_cue,
                "points_mm": [_point(p) for p in path.points_mm],
            }
            for path in prediction.paths
        ],
        "events": [
            {
                "kind": event.kind.value,
                "ball": event.ball,
                "position_mm": _point(event.position_mm),
                "other": event.other,
                "confidence": round(float(event.confidence), 3),
            }
            for event in prediction.events
        ],
    }


def _ball(ball: TrackedBall) -> dict[str, Any]:
    return {
        "id": ball.id,
        "position_mm": _point(ball.position_mm),
        "velocity_mm_s": _point(ball.velocity_mm_s),
        "cue": ball.is_cue,
        "visible": ball.visible,
    }


def _point(point: FloatArray, decimals: int = DECIMALS) -> list[float]:
    return [round(float(point[0]), decimals), round(float(point[1]), decimals)]
