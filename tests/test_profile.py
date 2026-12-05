"""Table profiles (ADR-0010)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest

from pooltrace import cli
from pooltrace.physics import EventKind
from pooltrace.profile import (
    ProfileError,
    default_profile,
    load_profile,
    profile_from_toml,
    profile_to_toml,
    save_profile,
    size_mismatch,
)
from pooltrace.simulation import ShotSettings, Simulator, table_specs
from pooltrace.table import size_by_name

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT = default_profile()


def test_the_default_profile_holds_the_m5_values_for_the_7ft_table() -> None:
    assert (DEFAULT.length_mm, DEFAULT.width_mm) == (1980.0, 990.0)
    assert DEFAULT.rolling_resistance == 0.0087
    assert DEFAULT.cushion_restitution == 0.65
    assert size_mismatch(DEFAULT, size_by_name("7ft")) is None


def test_a_profile_is_written_and_read_back_unchanged(tmp_path: Path) -> None:
    measured = {"clips": ["a.mp4", "b.mp4"], "rolls_used": 10, "date": "2026-12-05"}
    profile = DEFAULT.with_values(name='club "9ft"', length_mm=2540.0, width_mm=1270.0,
                                  rolling_resistance=0.011, measured=measured)  # fmt: skip
    path = tmp_path / "club.toml"

    save_profile(profile, path)
    again = load_profile(path)

    assert again == profile
    assert again.measured == measured


@pytest.mark.parametrize(
    ("change", "named"),
    [
        (("rolling_resistance = 0.0087", "rolling_resistance = 0.5"), "cloth.rolling_resistance"),
        (("restitution = 0.65", "restitution = true"), "cushions.restitution"),
        (("corner_width_mm = 118.0\n", ""), "pockets.corner_width_mm"),
        (("[pockets]", "[pockets]\nlarge = 1.0"), "pockets.large"),
        (('name = "default 7ft"', 'name = "default 7ft"\nlength = 2.0'), "length"),
        (("[cloth]", "[cloth"), "not valid TOML"),
    ],
)
def test_a_bad_profile_is_refused_naming_the_key(change: tuple[str, str], named: str) -> None:
    text = profile_to_toml(DEFAULT)
    assert change[0] in text

    with pytest.raises(ProfileError, match=named.replace(".", r"\.")):
        profile_from_toml(text.replace(*change))


def test_the_pooltool_table_has_the_profiles_dimensions() -> None:
    profile = DEFAULT.with_values(corner_width_mm=100.0, side_jaw_radius_mm=12.0,
                                  cushion_height_mm=40.0)  # fmt: skip

    specs = table_specs(profile)

    assert (specs.l, specs.w) == pytest.approx((1.98, 0.99))
    assert specs.corner_pocket_width == pytest.approx(0.100)
    assert specs.side_jaw_radius == pytest.approx(0.012)
    assert specs.cushion_height == pytest.approx(0.040)
    assert specs.corner_pocket_angle == pytest.approx(DEFAULT.corner_angle_deg)


def test_a_narrow_pocket_refuses_a_pot_that_the_default_one_takes() -> None:
    length, width = DEFAULT.length_mm, DEFAULT.width_mm
    cue = np.array([length - 400.0, width - 350.0])  # 50 mm off the line into pocket 3

    def pots(corner_width_mm: float) -> list[int | None]:
        simulator = Simulator(DEFAULT.with_values(corner_width_mm=corner_width_mm))
        prediction = simulator.predict(cue, np.array([1.0, 1.0]), {}, ShotSettings(1500.0))
        return [e.other for e in prediction.events if e.kind is EventKind.POCKET]

    assert pots(DEFAULT.corner_width_mm) == [3]
    assert pots(90.0) == []


def test_a_slower_cloth_stops_the_ball_sooner() -> None:
    cue, aim = np.array([300.0, 495.0]), np.array([1.0, 0.0])

    def stop_x(rolling_resistance: float) -> float:
        simulator = Simulator(DEFAULT.with_values(rolling_resistance=rolling_resistance))
        prediction = simulator.predict(cue, aim, {}, ShotSettings(500.0))  # stops mid-table
        return float(next(e.position_mm[0] for e in prediction.events if e.kind is EventKind.STOP))

    default, slower = stop_x(DEFAULT.rolling_resistance), stop_x(0.015)
    assert default < DEFAULT.length_mm - 100.0
    assert slower < default - 300.0


def test_a_profile_for_another_size_of_table_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "9ft.toml"
    save_profile(DEFAULT.with_values(name="club 9ft", length_mm=2540.0, width_mm=1270.0), path)

    with pytest.raises(ProfileError, match=r"2540 x 1270 mm but the calibrated table \(7ft\)"):
        cli._profile(str(path), size_by_name("7ft"))
    assert cli._profile(str(path), size_by_name("9ft")).name == "club 9ft"
    assert cli._profile(None, size_by_name("7ft")) == DEFAULT


@pytest.mark.parametrize(
    "command",
    [
        ["run"],
        ["replay", "clip.mp4", "--labels", "l.json"],
        ["measure-table", "c.mp4", "--out", "o"],
    ],
)
def test_run_replay_and_measure_table_take_a_profile(command: list[str]) -> None:
    parser = cli.build_parser()

    assert parser.parse_args([*command, "--profile", "club.toml"]).profile == "club.toml"
    assert parser.parse_args(command).profile is None  # the shipped default
