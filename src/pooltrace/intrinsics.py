"""Camera intrinsics from checkerboard images (ADR-0002, calibration step 1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
    from collections.abc import Iterable

    from numpy.typing import NDArray

    from pooltrace.types import FloatArray, Image

MIN_VIEWS = 5
"""Fewest checkerboard views accepted for a calibration."""

_SUBPIX_CRITERIA = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 1e-4)


@dataclass(frozen=True)
class Intrinsics:
    """Pinhole camera model with lens distortion, for one camera at one resolution."""

    camera_matrix: FloatArray
    """3x3 matrix with the focal lengths and principal point in pixels."""
    dist_coeffs: FloatArray
    """OpenCV distortion coefficients (k1, k2, p1, p2, k3)."""
    image_size: tuple[int, int]
    """Image width and height in pixels."""
    rms_error: float
    """RMS reprojection error of the calibration in pixels."""

    @property
    def fx(self) -> float:
        return float(self.camera_matrix[0, 0])

    @property
    def fy(self) -> float:
        return float(self.camera_matrix[1, 1])

    @property
    def cx(self) -> float:
        return float(self.camera_matrix[0, 2])

    @property
    def cy(self) -> float:
        return float(self.camera_matrix[1, 2])


def board_points(pattern: tuple[int, int], square_mm: float) -> FloatArray:
    """3D positions (mm, z = 0) of a checkerboard's inner corners, row by row."""
    columns, rows = pattern
    grid = np.mgrid[0:columns, 0:rows].T.reshape(-1, 2)
    points = np.zeros((columns * rows, 3), dtype=np.float64)
    points[:, :2] = grid * square_mm
    return points


def find_board(image: Image, pattern: tuple[int, int]) -> FloatArray | None:
    """Find a checkerboard's inner corners with sub-pixel accuracy, or ``None``."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image  # noqa: PLR2004
    found, corners = cv2.findChessboardCorners(gray, pattern)
    if not found:
        return None
    refined = cv2.cornerSubPix(gray, corners, (5, 5), (-1, -1), _SUBPIX_CRITERIA)
    return np.asarray(refined, dtype=np.float64).reshape(-1, 2)


def calibrate(
    images: Iterable[Image],
    pattern: tuple[int, int],
    square_mm: float,
) -> Intrinsics:
    """Estimate intrinsics from checkerboard images.

    Images in which the board is not found are skipped. Raises ``ValueError`` when
    fewer than ``MIN_VIEWS`` usable views remain.
    """
    object_points: list[NDArray[np.float32]] = []
    image_points: list[NDArray[np.float32]] = []
    image_size: tuple[int, int] | None = None
    board = board_points(pattern, square_mm).astype(np.float32)
    for image in images:
        height, width = image.shape[:2]
        if image_size is None:
            image_size = (width, height)
        elif image_size != (width, height):
            msg = "all calibration images must have the same size"
            raise ValueError(msg)
        corners = find_board(image, pattern)
        if corners is not None:
            object_points.append(board)
            image_points.append(corners.astype(np.float32))
    if image_size is None or len(image_points) < MIN_VIEWS:
        msg = f"need at least {MIN_VIEWS} views with the checkerboard, got {len(image_points)}"
        raise ValueError(msg)
    # k3 is left at zero: it only helps wide-angle lenses and overfits on ordinary webcams.
    rms, matrix, dist, _, _ = cv2.calibrateCamera(
        object_points, image_points, image_size, None, None, flags=cv2.CALIB_FIX_K3
    )
    return Intrinsics(
        camera_matrix=np.asarray(matrix, dtype=np.float64),
        dist_coeffs=np.asarray(dist, dtype=np.float64).reshape(-1),
        image_size=image_size,
        rms_error=float(rms),
    )
