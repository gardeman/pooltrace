"""The shot prediction drawn on the live views (ADR-0006)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest

from pooltrace import calibration as calib
from pooltrace.live import TOP_DOWN_PX_PER_MM, add_shot_overlay, render_live_views
from pooltrace.overlay import (
    CUE_PATH_COLOUR,
    MISS_COLOUR,
    OBJECT_PATH_COLOUR,
    POT_COLOUR,
    UNCERTAIN_COLOUR,
    ShotOverlay,
    camera_projection,
    describe,
    draw_prediction,
    top_down_projection,
)
from pooltrace.physics import EventKind, predict_shot
from pooltrace.profile import default_profile
from pooltrace.simulation import ShotSettings, Simulator
from pooltrace.table import BALL_RADIUS_MM, STANDARD_SIZES
from tests.synthetic import angled_camera, hd_intrinsics, render_table

if TYPE_CHECKING:
    from pooltrace.overlay import Projection
    from pooltrace.physics import ShotPrediction
    from pooltrace.types import FloatArray, Image

SIZE = STANDARD_SIZES[0]
L, W = SIZE.length_mm, SIZE.width_mm


@pytest.fixture(scope="module")
def scene() -> tuple[Image, calib.Calibration]:
    camera = angled_camera(L, W, 1700.0, 400.0, intrinsics=hd_intrinsics())
    corners = camera.project(np.array([[0, 0], [L, 0], [L, W], [0, W]], dtype=np.float64))
    calibration = calib.build_calibration(
        corners, camera.intrinsics, SIZE, calib.CornerSource.MANUAL
    )
    return render_table(camera, L, W, seed=0), calibration


def shot(
    cue: tuple[float, float], aim: tuple[float, float], **balls: tuple[float, float]
) -> ShotPrediction:
    return predict_shot(
        SIZE,
        np.array(cue),
        np.array(aim, dtype=np.float64),
        {int(k[1:]): np.array(v, dtype=np.float64) for k, v in balls.items()},
    )


def near(view: Image, point: FloatArray, colour: tuple[int, int, int], radius: int = 6) -> int:
    """Pixels within ``radius`` of the point that are close to the colour."""
    x, y = round(float(point[0])), round(float(point[1]))
    patch = view[max(y - radius, 0) : y + radius + 1, max(x - radius, 0) : x + radius + 1]
    distance = np.abs(patch.reshape(-1, 3).astype(int) - np.array(colour)).sum(axis=1)
    return int((distance < 40).sum())


def views(scene: tuple[Image, calib.Calibration], prediction: ShotPrediction) -> list[Image]:
    frame, calibration = scene
    camera_view, top_down_view = render_live_views(frame, calibration)
    return [
        draw_prediction(camera_view, prediction, SIZE, camera_projection(calibration)),
        draw_prediction(top_down_view, prediction, SIZE, top_down_projection(TOP_DOWN_PX_PER_MM)),
    ]


def projections(scene: tuple[Image, calib.Calibration]) -> list[Projection]:
    return [camera_projection(scene[1]), top_down_projection(TOP_DOWN_PX_PER_MM)]


def test_paths_are_drawn_white_for_the_cue_ball_and_cyan_for_the_object_ball(
    scene: tuple[Image, calib.Calibration],
) -> None:
    prediction = shot((400.0, 300.0), (1.0, 0.0), b1=(900.0, 330.0))
    cue_mid = np.array([[650.0, 300.0]])
    object_points = prediction.paths[1].points_mm
    object_mid = (object_points[0] + object_points[1])[None] / 2

    for view, project in zip(views(scene, prediction), projections(scene), strict=True):
        assert near(view, project(cue_mid, BALL_RADIUS_MM)[0], CUE_PATH_COLOUR) > 3
        assert near(view, project(object_mid, BALL_RADIUS_MM)[0], OBJECT_PATH_COLOUR) > 3


def test_a_sure_pot_is_green_a_long_pot_orange_and_a_miss_red(
    scene: tuple[Image, calib.Calibration],
) -> None:
    sure = shot((L - 400.0, W - 400.0), (1.0, 1.0), b1=(L - 300.0, W - 300.0))
    long_pot = shot((L - 700.0, W - 700.0), (1.0, 1.0), b1=(L - 300.0, W - 300.0))
    miss = shot((500.0, 300.0), (1.0, 1.0))
    pocket = np.array([[L - 20.0, W - 20.0]])
    miss_at = miss.events[-1].position_mm[None]

    for index, project in enumerate(projections(scene)):
        assert near(views(scene, sure)[index], project(pocket, 0.0)[0], POT_COLOUR) > 3
        assert near(views(scene, long_pot)[index], project(pocket, 0.0)[0], UNCERTAIN_COLOUR) > 3
        assert near(views(scene, miss)[index], project(miss_at, BALL_RADIUS_MM)[0], MISS_COLOUR) > 3


def test_the_colours_are_not_in_the_plain_views(scene: tuple[Image, calib.Calibration]) -> None:
    frame, calibration = scene
    plain = render_live_views(frame, calibration)
    points = np.array([[L - 20.0, W - 20.0], [650.0, 300.0], [1200.0, 500.0]])
    colours = [CUE_PATH_COLOUR, OBJECT_PATH_COLOUR, POT_COLOUR, UNCERTAIN_COLOUR, MISS_COLOUR]

    for view, project in zip(plain, projections(scene), strict=True):
        for point in project(points, BALL_RADIUS_MM):
            assert all(near(view, point, colour) == 0 for colour in colours)


def test_the_summary_names_the_ball_hit_and_the_pot() -> None:
    assert describe(shot((L - 400.0, W - 400.0), (1.0, 1.0), b1=(L - 300.0, W - 300.0))) == (
        "hits 1 (100%), pots it (100%)"
    )
    assert describe(shot((500.0, 300.0), (1.0, 1.0))) == "misses every ball"
    assert describe(shot((L - 300.0, W - 300.0), (1.0, 1.0))) == "cue ball potted"


def test_the_shot_overlay_adds_the_aim_point_and_summary_to_both_views(
    scene: tuple[Image, calib.Calibration],
) -> None:
    frame, calibration = scene
    plain = render_live_views(frame, calibration)
    prediction = shot((400.0, 300.0), (1.0, 0.0), b1=(900.0, 330.0))

    camera_view, top_down_view = add_shot_overlay(
        plain,
        calibration,
        ShotOverlay("mouse aim", prediction=prediction, aim_mm=np.array([1200.0, 300.0])),
    )
    help_only, _ = add_shot_overlay(plain, calibration, ShotOverlay("help"))

    height = camera_view.shape[0]
    assert not np.array_equal(camera_view[height - 40 :], plain[0][height - 40 :])
    assert not np.array_equal(camera_view[height - 40 :], help_only[height - 40 :])
    assert not np.array_equal(top_down_view, plain[1])


def test_a_physical_prediction_rings_where_each_ball_stops(
    scene: tuple[Image, calib.Calibration],
) -> None:
    simulator = Simulator(default_profile())
    prediction = simulator.predict(
        np.array([500.0, 495.0]), np.array([1.0, 0.0]), {1: np.array([1000.0, 495.0])},
        ShotSettings(1200.0),
    )  # fmt: skip
    stop = next(e for e in prediction.events if e.kind is EventKind.STOP and e.ball == 1)
    ring = stop.position_mm + np.array([[BALL_RADIUS_MM, 0.0]])

    for view, project in zip(views(scene, prediction), projections(scene), strict=True):
        assert near(view, project(ring, BALL_RADIUS_MM)[0], OBJECT_PATH_COLOUR, radius=3) > 0
