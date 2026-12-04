"""Camera intrinsics from checkerboard views (claim C2)."""

from __future__ import annotations

import numpy as np
import pytest

from pooltrace.intrinsics import calibrate, find_board
from tests.synthetic import render_checkerboard_views, true_intrinsics

PATTERN = (9, 6)
SQUARE_MM = 25.0
TOLERANCE = 0.02


def test_estimated_intrinsics_are_within_two_percent_of_the_truth() -> None:
    truth = true_intrinsics()
    views = render_checkerboard_views(truth, PATTERN, SQUARE_MM)

    estimated = calibrate(views, PATTERN, SQUARE_MM)

    assert estimated.image_size == truth.image_size
    assert estimated.fx == pytest.approx(truth.fx, rel=TOLERANCE)
    assert estimated.fy == pytest.approx(truth.fy, rel=TOLERANCE)
    assert estimated.cx == pytest.approx(truth.cx, rel=TOLERANCE)
    assert estimated.cy == pytest.approx(truth.cy, rel=TOLERANCE)


def test_the_board_is_found_in_every_rendered_view() -> None:
    views = render_checkerboard_views(true_intrinsics(), PATTERN, SQUARE_MM, count=6)
    for view in views:
        corners = find_board(view, PATTERN)
        assert corners is not None
        assert corners.shape == (PATTERN[0] * PATTERN[1], 2)


def test_too_few_views_are_rejected() -> None:
    blank = np.full((480, 640, 3), 128, dtype=np.uint8)
    with pytest.raises(ValueError, match="at least"):
        calibrate([blank] * 3, PATTERN, SQUARE_MM)
