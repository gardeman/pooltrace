"""Pool ball and table constants, and snapping a measured table to a standard size.

Table coordinates are millimetres with the origin at a playfield corner, x along the
long side, y along the short side and z along the table normal (ADR-0004).
"""

from __future__ import annotations

from dataclasses import dataclass

BALL_DIAMETER_MM = 57.15
BALL_RADIUS_MM = BALL_DIAMETER_MM / 2
PLAYFIELD_ASPECT = 2.0
"""Playfield length divided by width, the same for every standard table."""

MAX_SNAP_ERROR = 0.05
"""Largest relative difference between a measured and a standard length that still snaps."""


@dataclass(frozen=True)
class TableSize:
    """A standard pool table playfield."""

    name: str
    length_mm: float
    width_mm: float


STANDARD_SIZES: tuple[TableSize, ...] = (
    TableSize("7ft", 1980.0, 990.0),
    TableSize("8ft", 2240.0, 1120.0),
    TableSize("9ft", 2540.0, 1270.0),
)


def size_by_name(name: str) -> TableSize:
    """Look up a standard table size by name, such as ``"8ft"``."""
    for size in STANDARD_SIZES:
        if size.name == name:
            return size
    known = ", ".join(size.name for size in STANDARD_SIZES)
    msg = f"unknown table size {name!r}; expected one of {known}"
    raise ValueError(msg)


def playfield_length_mm(length_units: float, ball_diameter_units: float) -> float:
    """Convert a playfield length to millimetres using a ball measured in the same units."""
    if length_units <= 0 or ball_diameter_units <= 0:
        msg = "lengths must be positive"
        raise ValueError(msg)
    return length_units * BALL_DIAMETER_MM / ball_diameter_units


def snap_table_size(length_mm: float) -> TableSize | None:
    """Snap a measured playfield length to the nearest standard table size.

    Returns ``None`` when the measurement is more than ``MAX_SNAP_ERROR`` away from
    every standard size, so the caller can ask the user instead of guessing.
    """
    best = min(STANDARD_SIZES, key=lambda size: abs(length_mm - size.length_mm))
    if abs(length_mm - best.length_mm) / best.length_mm > MAX_SNAP_ERROR:
        return None
    return best
