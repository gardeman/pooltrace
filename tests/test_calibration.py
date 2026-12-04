"""Calibration storage and drift check (claim C7), plus the top-down warp and ball size."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.ballsize import cue_ball_diameter_px
from pooltrace.outline import detect_playfield
from pooltrace.pose import homography, orient_corners
from pooltrace.table import BALL_DIAMETER_MM, STANDARD_SIZES, playfield_length_mm, snap_table_size
from pooltrace.warp import top_down
from tests.synthetic import SyntheticCamera, angled_camera, look_at, render_table

if TYPE_CHECKING:
    from pathlib import Path

SIZE = STANDARD_SIZES[1]


@pytest.fixture
def camera() -> SyntheticCamera:
    return angled_camera(SIZE.length_mm, SIZE.width_mm)


@pytest.fixture
def calibration(camera: SyntheticCamera) -> calib.Calibration:
    detection = detect_playfield(render_table(camera, SIZE.length_mm, SIZE.width_mm))
    assert detection.corners is not None
    return calib.build_calibration(
        detection.corners, camera.intrinsics, SIZE, calib.CornerSource.AUTO
    )


def test_calibration_round_trips_through_a_file_without_loss(
    calibration: calib.Calibration, tmp_path: Path
) -> None:
    path = tmp_path / "calibration.json"
    calib.save_calibration(calibration, path)
    loaded = calib.load_calibration(path)

    assert loaded.table == calibration.table
    assert loaded.source == calibration.source
    assert loaded.created_at == calibration.created_at
    np.testing.assert_array_equal(loaded.image_corners, calibration.image_corners)
    np.testing.assert_array_equal(loaded.image_to_table, calibration.image_to_table)
    np.testing.assert_array_equal(loaded.pose.rvec, calibration.pose.rvec)
    np.testing.assert_array_equal(loaded.pose.tvec, calibration.pose.tvec)
    np.testing.assert_array_equal(
        loaded.intrinsics.camera_matrix, calibration.intrinsics.camera_matrix
    )
    np.testing.assert_array_equal(loaded.intrinsics.dist_coeffs, calibration.intrinsics.dist_coeffs)
    assert loaded.intrinsics.image_size == calibration.intrinsics.image_size
    assert json.loads(path.read_text())["schema_version"] == calib.SCHEMA_VERSION


def test_intrinsics_round_trip_through_a_file(
    calibration: calib.Calibration, tmp_path: Path
) -> None:
    path = tmp_path / "intrinsics.json"
    calib.save_intrinsics(calibration.intrinsics, path)
    loaded = calib.load_intrinsics(path)
    np.testing.assert_array_equal(loaded.camera_matrix, calibration.intrinsics.camera_matrix)
    assert loaded.image_size == calibration.intrinsics.image_size


def test_an_unknown_schema_version_is_rejected(
    calibration: calib.Calibration, tmp_path: Path
) -> None:
    data = calib.calibration_to_dict(calibration)
    data["schema_version"] = 99
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps(data))
    with pytest.raises(calib.CalibrationFileError, match="schema version"):
        calib.load_calibration(path)


def test_a_file_with_missing_fields_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps({"schema_version": calib.SCHEMA_VERSION}))
    with pytest.raises(calib.CalibrationFileError, match="invalid calibration file"):
        calib.load_calibration(path)


def test_drift_check_accepts_the_unchanged_camera(
    calibration: calib.Calibration, camera: SyntheticCamera
) -> None:
    frame = render_table(camera, SIZE.length_mm, SIZE.width_mm, seed=42)
    result = calib.check_drift(calibration, frame)
    assert result.status is calib.DriftStatus.OK
    assert result.max_shift_px is not None
    assert result.max_shift_px <= calib.DRIFT_THRESHOLD_PX


def test_drift_check_rejects_a_moved_camera(
    calibration: calib.Calibration, camera: SyntheticCamera
) -> None:
    moved_centre = camera.centre + np.array([150.0, -80.0, 0.0])
    target = np.array([SIZE.length_mm / 2, SIZE.width_mm / 2, 0.0])
    moved = look_at(camera.intrinsics, moved_centre, target)
    frame = render_table(moved, SIZE.length_mm, SIZE.width_mm)

    result = calib.check_drift(calibration, frame)

    assert result.status is calib.DriftStatus.DRIFTED
    assert result.max_shift_px is not None
    assert result.max_shift_px > calib.DRIFT_THRESHOLD_PX


def test_drift_check_rejects_a_shifted_frame(
    calibration: calib.Calibration, camera: SyntheticCamera
) -> None:
    frame = render_table(camera, SIZE.length_mm, SIZE.width_mm)
    shifted = np.full_like(frame, 40)
    shifted[:, 20:] = frame[:, :-20]
    result = calib.check_drift(calibration, shifted)
    assert result.status is calib.DriftStatus.DRIFTED


def test_drift_check_is_unknown_when_the_table_is_not_visible(
    calibration: calib.Calibration,
) -> None:
    dark = np.full((720, 1280, 3), 30, dtype=np.uint8)
    result = calib.check_drift(calibration, dark)
    assert result.status is calib.DriftStatus.UNKNOWN
    assert result.max_shift_px is None


def test_top_down_view_measures_the_cue_ball_and_snaps_the_size(camera: SyntheticCamera) -> None:
    ball = np.array([SIZE.length_mm * 0.4, SIZE.width_mm * 0.6])
    frame = render_table(camera, SIZE.length_mm, SIZE.width_mm, balls=ball)
    detection = detect_playfield(frame)
    assert detection.corners is not None
    corners = orient_corners(detection.corners, camera.intrinsics)
    length_units, width_units = 2000.0, 1000.0

    view = top_down(
        frame, homography(corners, length_units, width_units), (length_units, width_units), 1.0
    )
    diameter = cue_ball_diameter_px(view)

    assert view.shape[:2] == (1000, 2000)
    assert diameter is not None
    expected = BALL_DIAMETER_MM * length_units / SIZE.length_mm
    assert diameter == pytest.approx(expected, rel=0.1)
    assert snap_table_size(playfield_length_mm(length_units, diameter)) == SIZE


def test_no_ball_means_no_size_estimate(camera: SyntheticCamera) -> None:
    frame = render_table(camera, SIZE.length_mm, SIZE.width_mm)
    view = top_down(frame, np.eye(3), (640.0, 360.0), 1.0)
    assert cue_ball_diameter_px(view) is None
