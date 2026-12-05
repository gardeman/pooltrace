"""The cue on labelled real frames of a player aiming (ADR-0007).

``data/m3-aim-stills.json`` describes how the shaft and the cue ball were labelled
(independently of the detector) and how the cue ball's travel direction was measured
from the clip. As for the M1 stills, the camera's own intrinsics are not in the
repository, so the calibration assumes a 70 degree horizontal field of view.
"""

from __future__ import annotations

import json
import math
from functools import cache
from pathlib import Path

import cv2
import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.cue import CueDetector, CueSighting
from pooltrace.intrinsics import Intrinsics
from pooltrace.pose import table_point_at_height
from pooltrace.table import size_by_name

DATA = Path(__file__).parent / "data"
LABELS = json.loads((DATA / "m3-aim-stills.json").read_text())
STILLS = sorted(LABELS["stills"])
MAX_LINE_PX = 2.0
"""Largest distance from the detected centreline to a labelled shaft point."""
MAX_TRAVEL_DEG = 2.5
"""Largest difference between the aim (default elevation) and where the ball went."""


@cache
def sighting(name: str) -> CueSighting | None:
    label = LABELS["stills"][name]
    crop = cv2.imread(str(DATA / name))
    assert crop is not None, f"missing test frame {name}"
    width, height = label["frame_size"]
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    x0, y0 = label["crop_origin"]
    frame[y0 : y0 + crop.shape[0], x0 : x0 + crop.shape[1]] = crop
    focal = (width / 2) / math.tan(math.radians(LABELS["assumed_horizontal_fov_deg"] / 2))
    matrix = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1.0]])
    intrinsics = Intrinsics(matrix, np.zeros(5), (width, height), rms_error=0.0)
    calibration = calib.build_calibration(
        np.array(label["playfield_corners"], dtype=np.float64),
        intrinsics,
        size_by_name(LABELS["table"]),
        calib.CornerSource.AUTO,
    )
    cue_ball = table_point_at_height(
        np.array(label["cue_ball_px"], dtype=np.float64), calibration.pose, intrinsics
    )
    return CueDetector(calibration).detect(frame, cue_ball)


@pytest.mark.parametrize("name", STILLS)
def test_the_detected_line_follows_the_labelled_shaft(name: str) -> None:
    found = sighting(name)

    assert found is not None
    for point in LABELS["stills"][name]["shaft_centre_px"]:
        offset = np.array(point) - found.line_point_px
        direction = found.line_direction_px
        distance = abs(float(direction[0] * offset[1] - direction[1] * offset[0]))
        assert distance < MAX_LINE_PX, (point, distance)


@pytest.mark.parametrize("name", STILLS)
def test_the_aim_matches_where_the_cue_ball_went(name: str) -> None:
    found = sighting(name)

    assert found is not None
    aim = math.degrees(math.atan2(found.aim[1], found.aim[0]))
    travel = LABELS["stills"][name]["cue_ball_travel_deg"]
    assert abs((aim - travel + 180.0) % 360.0 - 180.0) < MAX_TRAVEL_DEG, (aim, travel)
