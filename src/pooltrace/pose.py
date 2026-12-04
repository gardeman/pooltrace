"""Image-to-table homography, camera pose and ball-height correction (ADR-0002, mapping)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace.table import BALL_RADIUS_MM, PLAYFIELD_ASPECT

if TYPE_CHECKING:
    from pooltrace.intrinsics import Intrinsics
    from pooltrace.types import FloatArray


@dataclass(frozen=True)
class CameraPose:
    """Camera position and orientation relative to the table frame."""

    rvec: FloatArray
    """Rodrigues rotation vector, table frame to camera frame."""
    tvec: FloatArray
    """Translation, table frame to camera frame (mm)."""
    reprojection_error_px: float

    @property
    def rotation(self) -> FloatArray:
        matrix, _ = cv2.Rodrigues(self.rvec)
        return np.asarray(matrix, dtype=np.float64)

    @property
    def camera_centre(self) -> FloatArray:
        """Camera position in table coordinates (mm)."""
        return np.asarray(-self.rotation.T @ self.tvec, dtype=np.float64)

    @property
    def height_mm(self) -> float:
        """Distance from the camera to the cloth plane."""
        return abs(float(self.camera_centre[2]))

    @property
    def tilt_deg(self) -> float:
        """Angle between the optical axis and the table normal (0 = looking straight down)."""
        axis = self.rotation.T @ np.array([0.0, 0.0, 1.0])
        return math.degrees(math.acos(min(1.0, abs(float(axis[2])))))


def table_corners_mm(length_mm: float, width_mm: float) -> FloatArray:
    """Playfield corners in table coordinates, in the same order as the image corners."""
    return np.array(
        [[0.0, 0.0], [length_mm, 0.0], [length_mm, width_mm], [0.0, width_mm]],
        dtype=np.float64,
    )


def homography(image_corners: FloatArray, length_mm: float, width_mm: float) -> FloatArray:
    """Homography mapping image pixels to table millimetres on the cloth plane."""
    matrix, _ = cv2.findHomography(image_corners, table_corners_mm(length_mm, width_mm))
    return np.asarray(matrix, dtype=np.float64)


def image_to_table(matrix: FloatArray, points: FloatArray) -> FloatArray:
    """Map Nx2 image points to table millimetres with a homography."""
    mapped = cv2.perspectiveTransform(points.reshape(-1, 1, 2).astype(np.float64), matrix)
    return np.asarray(mapped, dtype=np.float64).reshape(-1, 2)


def solve_pose(
    image_corners: FloatArray, length_mm: float, width_mm: float, intrinsics: Intrinsics
) -> CameraPose:
    """Camera pose from the four playfield corners and the intrinsics."""
    object_points = np.zeros((4, 3), dtype=np.float64)
    object_points[:, :2] = table_corners_mm(length_mm, width_mm)
    found, rvec, tvec = cv2.solvePnP(
        object_points,
        image_corners.astype(np.float64),
        intrinsics.camera_matrix,
        intrinsics.dist_coeffs,
        flags=cv2.SOLVEPNP_IPPE,
    )
    if not found:
        msg = "solvePnP found no pose for the table corners"
        raise ValueError(msg)
    projected, _ = cv2.projectPoints(
        object_points, rvec, tvec, intrinsics.camera_matrix, intrinsics.dist_coeffs
    )
    residuals = np.asarray(projected, dtype=np.float64).reshape(-1, 2) - image_corners
    error = float(np.sqrt(np.mean(np.sum(residuals**2, axis=1))))
    return CameraPose(
        rvec=np.asarray(rvec, dtype=np.float64).reshape(3),
        tvec=np.asarray(tvec, dtype=np.float64).reshape(3),
        reprojection_error_px=error,
    )


def orient_corners(image_corners: FloatArray, intrinsics: Intrinsics) -> FloatArray:
    """Reorder clockwise corners so the first side is a long side of the table.

    Only the true 2:1 assignment gives a consistent pose, so the rotation of the corner
    order with the lower reprojection error wins (ADR-0004, table orientation).
    """
    length, width = PLAYFIELD_ASPECT, 1.0
    as_given = solve_pose(image_corners, length, width, intrinsics)
    rotated_corners = np.roll(image_corners, -1, axis=0)
    rotated = solve_pose(rotated_corners, length, width, intrinsics)
    if rotated.reprojection_error_px < as_given.reprojection_error_px:
        return rotated_corners
    return image_corners


def table_point_at_height(
    image_point: FloatArray,
    pose: CameraPose,
    intrinsics: Intrinsics,
    height_mm: float = BALL_RADIUS_MM,
) -> FloatArray:
    """Table position (mm) of an image point that lies ``height_mm`` above the cloth.

    Used for ball centres, which sit one ball radius above the cloth and would be
    displaced away from the camera if mapped onto the cloth plane.
    """
    undistorted = cv2.undistortPoints(
        image_point.reshape(1, 1, 2).astype(np.float64),
        intrinsics.camera_matrix,
        intrinsics.dist_coeffs,
    )
    ray_camera = np.append(np.asarray(undistorted, dtype=np.float64).reshape(2), 1.0)
    ray_table = pose.rotation.T @ ray_camera
    centre = pose.camera_centre
    # The camera may sit on either side of z = 0 depending on the corner order, so
    # "above the cloth" means towards the camera.
    target_z = math.copysign(height_mm, float(centre[2]))
    scale = (target_z - centre[2]) / ray_table[2]
    return np.asarray((centre + scale * ray_table)[:2], dtype=np.float64)


def table_to_image(
    points_mm: FloatArray,
    pose: CameraPose,
    intrinsics: Intrinsics,
    height_mm: float = BALL_RADIUS_MM,
) -> FloatArray:
    """Camera pixels of Nx2 table points lying ``height_mm`` above the cloth (ball centres).

    The inverse of ``table_point_at_height``, for drawing table positions on the frame.
    """
    points = np.atleast_2d(points_mm).astype(np.float64)
    target_z = math.copysign(height_mm, float(pose.camera_centre[2]))
    points3 = np.column_stack([points, np.full(len(points), target_z)])
    projected, _ = cv2.projectPoints(
        points3, pose.rvec, pose.tvec, intrinsics.camera_matrix, intrinsics.dist_coeffs
    )
    return np.asarray(projected, dtype=np.float64).reshape(-1, 2)
