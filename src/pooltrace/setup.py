"""Camera and table calibration, step by step, for clients of ``pooltrace serve``
(ADR-0011). The same core as ``pooltrace intrinsics`` and ``pooltrace calibrate``
(ADR-0004), without windows: each step takes the current frame and reports what it found.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from pooltrace import calibration as calib
from pooltrace.ballsize import cue_ball_diameter_px
from pooltrace.intrinsics import MIN_VIEWS, Intrinsics, calibrate, find_board
from pooltrace.outline import detect_playfield
from pooltrace.pose import homography, orient_corners
from pooltrace.table import PLAYFIELD_ASPECT, TableSize, playfield_length_mm, snap_table_size
from pooltrace.warp import top_down

if TYPE_CHECKING:
    from pooltrace.types import FloatArray, Image

NORMALISED_LENGTH = 2000.0
"""Length of the top-down view in which the cue ball is measured, in arbitrary units."""


class SetupError(ValueError):
    """A calibration step that cannot be done, with a message for the user."""


def estimate_size(frame: Image, corners: FloatArray, intrinsics: Intrinsics) -> TableSize | None:
    """Snap the table size from the cue ball, measured in a normalised top-down view."""
    oriented = orient_corners(corners, intrinsics)
    width_units = NORMALISED_LENGTH / PLAYFIELD_ASPECT
    view = top_down(
        frame,
        homography(oriented, NORMALISED_LENGTH, width_units),
        (NORMALISED_LENGTH, width_units),
        1.0,
    )
    diameter = cue_ball_diameter_px(view)
    if diameter is None:
        return None
    return snap_table_size(playfield_length_mm(NORMALISED_LENGTH, diameter))


@dataclass
class CameraSession:
    """Grabbing checkerboard views for the camera's intrinsics."""

    pattern: tuple[int, int]
    square_mm: float
    views: list[Image] = field(default_factory=list)

    def grab(self, frame: Image) -> dict[str, Any]:
        """Keep ``frame`` if the board is in it; report whether it was and the views so far."""
        corners = find_board(frame, self.pattern)
        if corners is not None:
            self.views.append(frame)
        return {
            "found": corners is not None,
            "corners_px": corners.tolist() if corners is not None else None,
            "views": len(self.views),
            "needed": MIN_VIEWS,
        }

    def finish(self) -> Intrinsics:
        if len(self.views) < MIN_VIEWS:
            msg = f"{len(self.views)} views with the board; at least {MIN_VIEWS} are needed"
            raise SetupError(msg)
        return calibrate(self.views, self.pattern, self.square_mm)


@dataclass(frozen=True)
class TableProposal:
    """The outline found in one frame, and the table size it suggests."""

    corners_px: FloatArray | None
    confidence: float
    confident: bool
    reason: str
    size: TableSize | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "corners_px": self.corners_px.tolist() if self.corners_px is not None else None,
            "confidence": round(float(self.confidence), 3),
            "confident": self.confident,
            "reason": self.reason,
            "size": self.size.name if self.size is not None else None,
        }


def propose_table(frame: Image, intrinsics: Intrinsics) -> TableProposal:
    """Detect the playfield outline in ``frame`` and estimate the table size."""
    detection = detect_playfield(frame)
    size = None
    if detection.corners is not None:
        size = estimate_size(frame, detection.corners, intrinsics)
    return TableProposal(
        detection.corners, detection.confidence, detection.confident, detection.reason, size
    )


def accept_table(
    corners_px: FloatArray, intrinsics: Intrinsics, size: TableSize, source: calib.CornerSource
) -> calib.Calibration:
    """The calibration from four playfield corners (detected or picked) and a size."""
    corners = np.asarray(corners_px, dtype=np.float64)
    if corners.shape != (4, 2):
        msg = "four corners (x, y in camera pixels) are needed"
        raise SetupError(msg)
    return calib.build_calibration(corners, intrinsics, size, source)
