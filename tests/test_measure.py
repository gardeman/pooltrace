"""Measuring a table's cloth and cushions from tracks (ADR-0010)."""

from __future__ import annotations

import numpy as np
import pytest

from pooltrace.measure import (
    GRAVITY_MM_S2,
    Bounce,
    detect_clip,
    find_bounces,
    find_rolls,
    fit_restitution,
    fit_rolling_resistance,
    format_measurement,
    measure,
    measured_profile,
)
from pooltrace.profile import default_profile
from pooltrace.simulation import cushion_bounce
from pooltrace.table import BALL_RADIUS_MM, STANDARD_SIZES
from tests.test_balls import scene

FPS = 29.0
PROFILE = default_profile()
TABLE = PROFILE.table_size
RNG = np.random.default_rng(3)


def rolling_track(
    rolling_resistance: float, speed_mm_s: float, noise_mm: float = 0.5
) -> np.ndarray:
    """A ball rolling along +x from (300, 400) with constant deceleration, then at rest."""
    deceleration = rolling_resistance * GRAVITY_MM_S2
    stop_s = speed_mm_s / deceleration
    times = np.arange(0.0, stop_s + 1.5, 1.0 / FPS)
    rolling = np.minimum(times, stop_s)
    x = 300.0 + speed_mm_s * rolling - deceleration * rolling**2 / 2
    points = np.column_stack([x, np.full_like(x, 400.0)]) + RNG.normal(0, noise_mm, (len(x), 2))
    return np.column_stack([times, points])


def bouncing_track(normal_in: float, normal_out: float, along: float) -> np.ndarray:
    """A ball running into the y = W cushion and back, at constant velocities."""
    line = TABLE.width_mm - BALL_RADIUS_MM
    times = np.arange(0.0, 1.0, 1.0 / FPS)
    hit = 0.5
    y = np.where(times < hit, line - normal_in * (hit - times), line - normal_out * (times - hit))
    x = 800.0 + along * times
    return np.column_stack([times, x, y])


def test_a_ball_rolling_to_a_stop_gives_its_rolling_resistance() -> None:
    rolls = [roll for roll in find_rolls("clip", {7: rolling_track(0.010, 700.0)}) if roll.used]

    assert len(rolls) == 1  # jitter at rest may add tiny "rolls", listed but not used
    assert rolls[0].track == 7
    assert rolls[0].rolling_resistance == pytest.approx(0.010, abs=0.001)
    # "at rest" is within 6 mm for 0.5 s, so the stop is found a little early
    assert rolls[0].stop_s == pytest.approx(700.0 / (0.010 * GRAVITY_MM_S2), abs=0.4)


def test_the_median_of_the_used_rolls_is_the_rolling_resistance() -> None:
    histories = {i: rolling_track(u, 600.0) for i, u in enumerate((0.008, 0.009, 0.010, 0.011))}
    histories[9] = rolling_track(0.03, 30.0)  # too short to use

    rolls = find_rolls("clip", histories)
    fit = fit_rolling_resistance(rolls)

    assert sorted({roll.track for roll in rolls if roll.used}) == [0, 1, 2, 3]
    assert fit is not None
    assert fit[0] == pytest.approx(0.0095, abs=0.0007)
    assert fit[1][0] < fit[0] < fit[1][1]


def test_a_ball_off_a_cushion_is_a_bounce_with_its_speeds() -> None:
    bounces = find_bounces("clip", {3: bouncing_track(800.0, 480.0, 300.0)}, TABLE)

    assert len(bounces) == 1
    bounce = bounces[0]
    assert (bounce.track, bounce.cushion) == (3, "y = W")
    assert bounce.normal_in_mm_s == pytest.approx(800.0, rel=0.01)
    assert bounce.normal_out_mm_s == pytest.approx(480.0, rel=0.01)
    assert bounce.tangential_in_mm_s == pytest.approx(300.0, rel=0.01)
    assert bounce.ratio == pytest.approx(0.6, abs=0.01)


def test_a_ball_that_stops_short_of_the_cushion_is_no_bounce() -> None:
    track = rolling_track(0.01, 600.0)

    assert find_bounces("clip", {1: track}, TABLE) == []


def test_the_restitution_that_made_the_bounces_is_found_again() -> None:
    bounces = [
        Bounce("clip", 1, 0.0, "y = W", speed, out, along)
        for speed, along in ((500.0, 100.0), (900.0, -300.0), (1400.0, 600.0))
        if (out := cushion_bounce(PROFILE, 0.72, speed, along)) is not None
    ]

    fit = fit_restitution(bounces, PROFILE)

    assert len(bounces) == 3
    assert fit is not None
    assert fit[0] == pytest.approx(0.72)
    assert fit[1] < 0.01


def test_a_measured_profile_keeps_the_base_and_records_the_measurement() -> None:
    histories = {i: rolling_track(u, 600.0) for i, u in enumerate((0.009, 0.010, 0.011))}
    histories[5] = bouncing_track(800.0, 360.0, 300.0)

    measurement = measure({"a.mp4": histories}, TABLE, PROFILE)
    profile = measured_profile(PROFILE, measurement, "club")
    report = format_measurement(measurement)

    assert profile.name == "club"
    assert profile.rolling_resistance == pytest.approx(0.010, abs=0.001)
    assert profile.cushion_restitution == measurement.cushion_restitution
    assert profile.cushion_restitution < PROFILE.cushion_restitution  # a 0.45 ratio
    assert profile.corner_width_mm == PROFILE.corner_width_mm
    assert profile.measured["clips"] == ["a.mp4"]
    assert (profile.measured["rolls_used"], profile.measured["bounces"]) == (3, 1)
    assert report.count("a.mp4") == len(measurement.rolls) + 1  # a line for each
    assert f"rolling resistance: {profile.rolling_resistance:.4f} (median of 3 used" in report
    assert "cushion restitution: 0." in report


def test_nothing_measured_keeps_the_base_values() -> None:
    measurement = measure({"empty.mp4": {}}, TABLE, PROFILE)

    profile = measured_profile(PROFILE, measurement, "same")

    assert profile.rolling_resistance == PROFILE.rolling_resistance
    assert profile.cushion_restitution == PROFILE.cushion_restitution
    assert "no usable free roll" in format_measurement(measurement)
    assert "no cushion bounce" in format_measurement(measurement)


def test_every_frame_is_searched_and_the_balls_tracked() -> None:
    _, calibration, truth, frame = scene(STANDARD_SIZES[0], 1700.0, 400.0)

    histories = detect_clip([frame] * 4, calibration, FPS)

    lengths = {len(history) for history in histories.values()}
    assert len(histories) == len(truth)
    assert len(lengths) == 1  # every ball from the frame its track is confirmed on
    assert all(np.allclose(np.diff(history[:, 0]), 1 / FPS) for history in histories.values())
