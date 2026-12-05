"""Table profiles: how one table plays, as a TOML file (ADR-0010).

A profile holds the playfield size, the pocket and cushion geometry, the cloth's rolling
resistance and the cushions' restitution. The physical model (``pooltrace.simulation``)
builds its table from it; ``pooltrace measure-table`` writes one from recorded clips.
Lengths are in millimetres. The default profile ships with the package
(``profiles/default.toml``): the 7 ft table of the test clips, measured in M5.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, field, replace
from importlib import resources
from typing import TYPE_CHECKING, Any

from pooltrace.table import TableSize

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

SIZE_TOLERANCE = 0.01
"""Largest relative difference between a profile's and the calibration's size."""
DEFAULT_PROFILE = "profiles/default.toml"


class ProfileError(ValueError):
    """A profile file that cannot be used, naming the key at fault."""


@dataclass(frozen=True)
class _Key:
    section: str
    key: str
    low: float
    high: float


# Each number in a profile: where it lives in the file and its plausible range.
_KEYS: dict[str, _Key] = {
    "length_mm": _Key("", "length_mm", 1000.0, 4000.0),
    "width_mm": _Key("", "width_mm", 500.0, 2000.0),
    "rolling_resistance": _Key("cloth", "rolling_resistance", 0.001, 0.05),
    "cushion_restitution": _Key("cushions", "restitution", 0.2, 1.0),
    "cushion_width_mm": _Key("cushions", "width_mm", 10.0, 100.0),
    "cushion_height_mm": _Key("cushions", "height_mm", 25.0, 50.0),
    "corner_width_mm": _Key("pockets", "corner_width_mm", 80.0, 200.0),
    "corner_angle_deg": _Key("pockets", "corner_angle_deg", 0.0, 20.0),
    "corner_depth_mm": _Key("pockets", "corner_depth_mm", 0.0, 150.0),
    "corner_radius_mm": _Key("pockets", "corner_radius_mm", 20.0, 150.0),
    "corner_jaw_radius_mm": _Key("pockets", "corner_jaw_radius_mm", 0.0, 60.0),
    "side_width_mm": _Key("pockets", "side_width_mm", 80.0, 200.0),
    "side_angle_deg": _Key("pockets", "side_angle_deg", 0.0, 20.0),
    "side_depth_mm": _Key("pockets", "side_depth_mm", 0.0, 150.0),
    "side_radius_mm": _Key("pockets", "side_radius_mm", 20.0, 150.0),
    "side_jaw_radius_mm": _Key("pockets", "side_jaw_radius_mm", 0.0, 60.0),
}
_SECTIONS = ("", "cloth", "cushions", "pockets")
_COMMENTS = {
    "": "# pooltrace table profile (ADR-0010). Lengths in millimetres.",
    "cloth": "# Rolling resistance: deceleration of a rolling ball / g.",
    "cushions": "# Restitution as pooltool uses it; width and height of the cushion nose.",
    "pockets": "# Pocket mouths as in pooltool's table specification.",
}


@dataclass(frozen=True)
class TableProfile:
    """How one table plays (ADR-0010)."""

    name: str
    length_mm: float
    width_mm: float
    rolling_resistance: float
    cushion_restitution: float
    cushion_width_mm: float
    cushion_height_mm: float
    corner_width_mm: float
    corner_angle_deg: float
    corner_depth_mm: float
    corner_radius_mm: float
    corner_jaw_radius_mm: float
    side_width_mm: float
    side_angle_deg: float
    side_depth_mm: float
    side_radius_mm: float
    side_jaw_radius_mm: float
    measured: Mapping[str, Any] = field(default_factory=dict, compare=False)
    """How the profile was measured, if it was (``pooltrace measure-table``)."""

    @property
    def table_size(self) -> TableSize:
        return TableSize(self.name, self.length_mm, self.width_mm)

    def with_values(self, **values: Any) -> TableProfile:
        """A copy with some values replaced, checked like a loaded file."""
        return _checked(replace(self, **values))


def default_profile() -> TableProfile:
    """The profile shipped with pooltrace: the test clips' 7 ft table (M5)."""
    text = resources.files("pooltrace").joinpath(DEFAULT_PROFILE).read_text()
    return profile_from_toml(text, DEFAULT_PROFILE)


def load_profile(path: Path) -> TableProfile:
    return profile_from_toml(path.read_text(), str(path))


def save_profile(profile: TableProfile, path: Path) -> None:
    path.write_text(profile_to_toml(profile))


def profile_from_toml(text: str, source: str = "profile") -> TableProfile:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        msg = f"{source}: not valid TOML ({error})"
        raise ProfileError(msg) from error
    _refuse_unknown(data, source)
    name = data.get("name")
    if not isinstance(name, str) or not name:
        msg = f"{source}: 'name' must be a non-empty string"
        raise ProfileError(msg)
    values: dict[str, Any] = {"name": name}
    for attribute, spec in _KEYS.items():
        section = data.get(spec.section, {}) if spec.section else data
        where = f"{spec.section}.{spec.key}" if spec.section else spec.key
        value = section.get(spec.key) if isinstance(section, dict) else None
        if isinstance(value, bool) or not isinstance(value, int | float):
            msg = f"{source}: '{where}' is missing or not a number"
            raise ProfileError(msg)
        values[attribute] = float(value)
    measured = data.get("measured", {})
    if not isinstance(measured, dict):
        msg = f"{source}: 'measured' must be a table"
        raise ProfileError(msg)
    return _checked(TableProfile(**values, measured=measured), source)


def profile_to_toml(profile: TableProfile) -> str:
    lines: list[str] = []
    for section in _SECTIONS:
        if section:
            lines += ["", f"[{section}]"]
        lines.append(_COMMENTS[section])
        if not section:
            lines.append(f"name = {_toml_value(profile.name)}")
        lines += [
            f"{spec.key} = {_toml_value(getattr(profile, attribute))}"
            for attribute, spec in _KEYS.items()
            if spec.section == section
        ]
    if profile.measured:
        lines += ["", "[measured]"]
        lines += [f"{key} = {_toml_value(value)}" for key, value in profile.measured.items()]
    return "\n".join(lines) + "\n"


def size_mismatch(profile: TableProfile, table: TableSize) -> str | None:
    """Why ``profile`` cannot be used with a calibration of ``table``, if it cannot."""
    for what, mine, theirs in (
        ("length", profile.length_mm, table.length_mm),
        ("width", profile.width_mm, table.width_mm),
    ):
        if abs(mine - theirs) > SIZE_TOLERANCE * theirs:
            return (
                f"table profile '{profile.name}' is {profile.length_mm:.0f} x "
                f"{profile.width_mm:.0f} mm but the calibrated table ({table.name}) is "
                f"{table.length_mm:.0f} x {table.width_mm:.0f} mm ({what} differs by more "
                f"than {SIZE_TOLERANCE:.0%}); use a profile for this table"
            )
    return None


def _refuse_unknown(data: dict[str, Any], source: str) -> None:
    known = {spec.key for spec in _KEYS.values() if not spec.section} | {"name", "measured"}
    known |= {section for section in _SECTIONS if section}
    for key, value in data.items():
        if key not in known:
            msg = f"{source}: unknown key '{key}'"
            raise ProfileError(msg)
        if key in _SECTIONS and isinstance(value, dict):
            allowed = {spec.key for spec in _KEYS.values() if spec.section == key}
            for inner in value:
                if inner not in allowed:
                    msg = f"{source}: unknown key '{key}.{inner}'"
                    raise ProfileError(msg)


def _checked(profile: TableProfile, source: str = "profile") -> TableProfile:
    for attribute, spec in _KEYS.items():
        value = getattr(profile, attribute)
        if not spec.low <= value <= spec.high:
            where = f"{spec.section}.{spec.key}" if spec.section else spec.key
            msg = f"{source}: '{where}' = {value} is outside {spec.low}-{spec.high}"
            raise ProfileError(msg)
    return profile


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(float(value)) if isinstance(value, float) else str(value)
    if isinstance(value, str):
        return json.dumps(value)  # a TOML basic string uses the same escapes
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    msg = f"cannot write {value!r} to a profile"
    raise ProfileError(msg)
