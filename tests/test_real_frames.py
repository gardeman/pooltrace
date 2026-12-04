"""Outline detection on real camera frames from the table (claim C3).

``data/table-lamp-angled.jpg`` is a 1920x1080 frame from the ceiling webcam at the
table, cropped from a screenshot of the ``pooltrace intrinsics`` window (so it carries
that window's caption over the top rail). It shows what synthetic renders do not: the
cushions are covered in the same cloth as the bed, the table lamp washes out the cloth
in the middle, a pocket and a ball sit in the corners, and lamp shades cover the near
rail.

The expected corners were labelled by hand: brightness profiles were traced across
each cushion to where the flat bed meets the darker cushion face, a line was fitted
per side, and neighbouring lines were intersected. They are uncertain to a few pixels,
most at the top-left corner, which lies in a pocket at the edge of the frame.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from pooltrace.outline import detect_playfield

FRAME = Path(__file__).parent / "data" / "table-lamp-angled.jpg"
LABELLED_CORNERS = np.array(
    [[29.3, 136.5], [1850.8, 220.7], [1617.9, 898.5], [231.7, 838.4]],
)
"""Playfield corners in the full-size frame, clockwise from the top-left."""
CORNER_TOLERANCE_PX = 10.0
"""About 12 mm on this table; the labels themselves are uncertain to a few pixels."""


@pytest.fixture(scope="module")
def frame() -> np.ndarray:
    image = cv2.imread(str(FRAME))
    assert image is not None, f"missing test frame {FRAME}"
    return np.asarray(image, dtype=np.uint8)


@pytest.mark.parametrize(("width", "height"), [(1920, 1080), (1280, 720)], ids=["1080p", "720p"])
def test_the_playfield_is_found_on_the_real_table(
    frame: np.ndarray, width: int, height: int
) -> None:
    scale = width / frame.shape[1]
    resized = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)

    detection = detect_playfield(np.asarray(resized, dtype=np.uint8))

    assert detection.confident, detection.reason
    assert detection.corners is not None
    errors = np.hypot(*(detection.corners / scale - LABELLED_CORNERS).T)
    assert errors.max() <= CORNER_TOLERANCE_PX, errors


@pytest.mark.parametrize("gain", [0.7, 1.3], ids=["darker", "brighter"])
def test_detection_holds_under_other_exposures(frame: np.ndarray, gain: float) -> None:
    exposed = np.clip(frame.astype(np.float64) * gain, 0, 255).astype(np.uint8)

    detection = detect_playfield(exposed)

    assert detection.confident, detection.reason
    assert detection.corners is not None
    errors = np.hypot(*(detection.corners - LABELLED_CORNERS).T)
    assert errors.max() <= CORNER_TOLERANCE_PX, errors
