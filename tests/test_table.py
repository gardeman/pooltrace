"""Table size snapping (claim C5)."""

from __future__ import annotations

import pytest

from pooltrace.table import (
    BALL_DIAMETER_MM,
    MAX_SNAP_ERROR,
    STANDARD_SIZES,
    TableSize,
    playfield_length_mm,
    size_by_name,
    snap_table_size,
)


@pytest.mark.parametrize("size", STANDARD_SIZES, ids=lambda size: size.name)
@pytest.mark.parametrize("relative_error", [-0.049, -0.02, 0.0, 0.02, 0.049])
def test_measurements_within_five_percent_snap_to_the_standard_size(
    size: TableSize, relative_error: float
) -> None:
    length = size.length_mm * (1 + relative_error)
    assert snap_table_size(length) == size


@pytest.mark.parametrize("length_mm", [1500.0, 2110.0, 3000.0])
def test_measurements_far_from_every_standard_size_do_not_snap(length_mm: float) -> None:
    assert snap_table_size(length_mm) is None


def test_standard_sizes_are_two_to_one() -> None:
    for size in STANDARD_SIZES:
        assert size.length_mm == 2 * size.width_mm


def test_snap_tolerance_is_five_percent() -> None:
    assert pytest.approx(0.05) == MAX_SNAP_ERROR


def test_ball_diameter_scales_a_measured_length_to_millimetres() -> None:
    # A 9 ft playfield is 2540 mm, so it is 2540 / 57.15 ball diameters long.
    ball_px = 40.0
    length_px = 2540.0 / BALL_DIAMETER_MM * ball_px
    assert playfield_length_mm(length_px, ball_px) == pytest.approx(2540.0)
    assert snap_table_size(playfield_length_mm(length_px, ball_px)) == size_by_name("9ft")


def test_unknown_size_name_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown table size"):
        size_by_name("10ft")
