"""Ball detection and the cue ball on labelled real frames from the table (claims C3, C4).

``data/m1-stills.json`` describes how the ball centres in ``data/m1-*.jpg`` were
labelled (independently of the detector). The camera's own intrinsics are not in the
repository, so the calibration assumes a 70 degree horizontal field of view and no
lens distortion (ADR-0005); labels and detections are mapped to table millimetres
through the same calibration, so the measured error does not depend on that
assumption.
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
from pooltrace.balls import BallDetector
from pooltrace.intrinsics import Intrinsics
from pooltrace.outline import detect_playfield
from pooltrace.pose import table_point_at_height
from pooltrace.table import size_by_name

DATA = Path(__file__).parent / "data"
LABELS = json.loads((DATA / "m1-stills.json").read_text())
STILLS = sorted(LABELS["stills"])
MAX_ERROR_MM = 10.0
MATCH_MM = 30.0


@cache
def calibrated(name: str) -> tuple[np.ndarray, calib.Calibration]:
    image = cv2.imread(str(DATA / name))
    assert image is not None, f"missing test frame {name}"
    frame = np.asarray(image, dtype=np.uint8)
    height, width = frame.shape[:2]
    focal = (width / 2) / math.tan(math.radians(LABELS["assumed_horizontal_fov_deg"] / 2))
    matrix = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1.0]])
    intrinsics = Intrinsics(matrix, np.zeros(5), (width, height), rms_error=0.0)
    detection = detect_playfield(frame)
    assert detection.confident, detection.reason
    assert detection.corners is not None
    table = size_by_name(LABELS["table"])
    calibration = calib.build_calibration(
        detection.corners, intrinsics, table, calib.CornerSource.AUTO
    )
    return frame, calibration


def labelled_mm(name: str, calibration: calib.Calibration) -> np.ndarray:
    return np.array(
        [
            table_point_at_height(
                np.array(point, dtype=np.float64), calibration.pose, calibration.intrinsics
            )
            for point in LABELS["stills"][name]["balls_px"]
        ]
    )


@pytest.mark.parametrize("name", STILLS)
def test_every_labelled_ball_is_found_within_ten_millimetres(name: str) -> None:
    frame, calibration = calibrated(name)
    truth = labelled_mm(name, calibration)

    found = np.array([ball.position_mm for ball in BallDetector(calibration).detect(frame)])

    errors = [float(np.min(np.hypot(*(found - point).T))) for point in truth]
    missed = [index for index, error in enumerate(errors) if error > MATCH_MM]
    assert not missed, f"missed labelled balls {missed}"
    extras = [point for point in found if np.min(np.hypot(*(truth - point).T)) > MATCH_MM]
    assert not extras, f"detections that are not balls: {extras}"
    assert max(errors) <= MAX_ERROR_MM, errors


@pytest.mark.parametrize("name", STILLS)
def test_exactly_the_cue_ball_is_classified_as_the_cue_ball(name: str) -> None:
    frame, calibration = calibrated(name)
    cue = labelled_mm(name, calibration)[LABELS["stills"][name]["cue_index"]]

    cues = [ball for ball in BallDetector(calibration).detect(frame) if ball.is_cue]

    assert len(cues) == 1
    assert np.hypot(*(cues[0].position_mm - cue)) <= MAX_ERROR_MM
