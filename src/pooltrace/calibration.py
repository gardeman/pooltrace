"""Building, storing and drift-checking a table calibration (ADR-0004).

Automatic detection and the manual fallback both end in four image corners, and
``build_calibration`` turns them into a calibration the same way.
"""

from __future__ import annotations

import enum
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import numpy as np

from pooltrace.intrinsics import Intrinsics
from pooltrace.outline import detect_playfield
from pooltrace.pose import CameraPose, homography, orient_corners, solve_pose
from pooltrace.table import TableSize

if TYPE_CHECKING:
    from pathlib import Path

    from pooltrace.types import FloatArray, Image

SCHEMA_VERSION = 1
INTRINSICS_SCHEMA_VERSION = 1
DRIFT_THRESHOLD_PX = 8.0


class CalibrationFileError(ValueError):
    """A calibration file is missing fields or has an unsupported schema version."""


class CornerSource(enum.StrEnum):
    AUTO = "auto"
    MANUAL = "manual"


@dataclass(frozen=True)
class Calibration:
    """Everything needed to map the camera view to table coordinates."""

    intrinsics: Intrinsics
    table: TableSize
    image_corners: FloatArray
    """4x2 image corners; the first side runs along the table's long side."""
    image_to_table: FloatArray
    """3x3 homography from image pixels to table millimetres on the cloth plane."""
    pose: CameraPose
    source: CornerSource
    created_at: str
    """UTC timestamp in ISO 8601 format."""


def build_calibration(
    image_corners: FloatArray,
    intrinsics: Intrinsics,
    table: TableSize,
    source: CornerSource,
) -> Calibration:
    """Calibration from four clockwise image corners, detected or clicked."""
    oriented = orient_corners(image_corners, intrinsics)
    return Calibration(
        intrinsics=intrinsics,
        table=table,
        image_corners=oriented,
        image_to_table=homography(oriented, table.length_mm, table.width_mm),
        pose=solve_pose(oriented, table.length_mm, table.width_mm, intrinsics),
        source=source,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


# Storage


def intrinsics_to_dict(intrinsics: Intrinsics) -> dict[str, Any]:
    return {
        "camera_matrix": intrinsics.camera_matrix.tolist(),
        "dist_coeffs": intrinsics.dist_coeffs.tolist(),
        "image_size": list(intrinsics.image_size),
        "rms_error": intrinsics.rms_error,
    }


def intrinsics_from_dict(data: dict[str, Any]) -> Intrinsics:
    width, height = data["image_size"]
    return Intrinsics(
        camera_matrix=np.array(data["camera_matrix"], dtype=np.float64),
        dist_coeffs=np.array(data["dist_coeffs"], dtype=np.float64),
        image_size=(int(width), int(height)),
        rms_error=float(data["rms_error"]),
    )


def calibration_to_dict(calibration: Calibration) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "created_at": calibration.created_at,
        "source": calibration.source.value,
        "intrinsics": intrinsics_to_dict(calibration.intrinsics),
        "table": {
            "name": calibration.table.name,
            "length_mm": calibration.table.length_mm,
            "width_mm": calibration.table.width_mm,
        },
        "image_corners": calibration.image_corners.tolist(),
        "image_to_table": calibration.image_to_table.tolist(),
        "pose": {
            "rvec": calibration.pose.rvec.tolist(),
            "tvec": calibration.pose.tvec.tolist(),
            "reprojection_error_px": calibration.pose.reprojection_error_px,
        },
    }


def calibration_from_dict(data: dict[str, Any]) -> Calibration:
    version = data.get("schema_version")
    if version != SCHEMA_VERSION:
        msg = f"unsupported calibration schema version {version!r}, expected {SCHEMA_VERSION}"
        raise CalibrationFileError(msg)
    try:
        table = data["table"]
        pose = data["pose"]
        return Calibration(
            intrinsics=intrinsics_from_dict(data["intrinsics"]),
            table=TableSize(table["name"], float(table["length_mm"]), float(table["width_mm"])),
            image_corners=np.array(data["image_corners"], dtype=np.float64),
            image_to_table=np.array(data["image_to_table"], dtype=np.float64),
            pose=CameraPose(
                rvec=np.array(pose["rvec"], dtype=np.float64),
                tvec=np.array(pose["tvec"], dtype=np.float64),
                reprojection_error_px=float(pose["reprojection_error_px"]),
            ),
            source=CornerSource(data["source"]),
            created_at=str(data["created_at"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        msg = f"invalid calibration file: {error}"
        raise CalibrationFileError(msg) from error


def save_calibration(calibration: Calibration, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(calibration_to_dict(calibration), indent=2) + "\n")


def load_calibration(path: Path) -> Calibration:
    return calibration_from_dict(json.loads(path.read_text()))


def save_intrinsics(intrinsics: Intrinsics, path: Path) -> None:
    data = {"schema_version": INTRINSICS_SCHEMA_VERSION, **intrinsics_to_dict(intrinsics)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def load_intrinsics(path: Path) -> Intrinsics:
    data = json.loads(path.read_text())
    version = data.get("schema_version")
    if version != INTRINSICS_SCHEMA_VERSION:
        msg = f"unsupported intrinsics schema version {version!r}"
        raise CalibrationFileError(msg)
    try:
        return intrinsics_from_dict(data)
    except (KeyError, TypeError, ValueError) as error:
        msg = f"invalid intrinsics file: {error}"
        raise CalibrationFileError(msg) from error


# Drift check


class DriftStatus(enum.StrEnum):
    OK = "ok"
    DRIFTED = "drifted"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class DriftResult:
    status: DriftStatus
    max_shift_px: float | None
    """Largest corner displacement, or ``None`` when the outline was not found."""
    reason: str


def check_drift(
    calibration: Calibration, frame: Image, threshold_px: float = DRIFT_THRESHOLD_PX
) -> DriftResult:
    """Compare the playfield in a live frame with the calibrated corners."""
    detection = detect_playfield(frame)
    if not detection.confident or detection.corners is None:
        return DriftResult(DriftStatus.UNKNOWN, None, detection.reason)
    # Corner order may start at a different corner; compare against every rotation.
    stored = calibration.image_corners
    shifts = [
        float(np.max(np.linalg.norm(np.roll(detection.corners, k, axis=0) - stored, axis=1)))
        for k in range(4)
    ]
    shift = min(shifts)
    if shift > threshold_px:
        return DriftResult(DriftStatus.DRIFTED, shift, f"table moved by {shift:.1f} px")
    return DriftResult(DriftStatus.OK, shift, "calibration matches the live frame")
