"""Command-line entry point: ``pooltrace intrinsics | calibrate | run`` (ADR-0004).

This is the thin GUI shell around the calibration core; it needs a display and a
camera and is not covered by automated tests.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace import calibration as calib
from pooltrace.ballsize import cue_ball_diameter_px
from pooltrace.capture import Camera, CameraError
from pooltrace.intrinsics import MIN_VIEWS, Intrinsics, calibrate, find_board
from pooltrace.manual import CornerPicker
from pooltrace.outline import detect_playfield
from pooltrace.pose import homography, orient_corners
from pooltrace.table import (
    PLAYFIELD_ASPECT,
    STANDARD_SIZES,
    TableSize,
    playfield_length_mm,
    snap_table_size,
)
from pooltrace.warp import top_down

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pooltrace.types import FloatArray, Image

log = logging.getLogger("pooltrace")

KEY_ENTER = (13, 10)
KEY_ESCAPE = 27
KEY_SPACE = 32
WAIT_MS = 30
TOP_DOWN_PX_PER_MM = 0.4
SIZE_KEYS = {ord(size.name[0]): size for size in STANDARD_SIZES}
"""Keys 7, 8 and 9 pick a table size."""
GREEN = (0, 255, 0)
RED = (0, 0, 255)
YELLOW = (0, 255, 255)


def _key() -> int:
    return cv2.waitKey(WAIT_MS) & 0xFF


def _draw_outline(frame: Image, corners: FloatArray, colour: tuple[int, int, int]) -> Image:
    shown = frame.copy()
    polygon = corners.reshape(-1, 1, 2).round().astype(np.int32)
    cv2.polylines(shown, [polygon], isClosed=True, color=colour, thickness=2)
    return shown


def _caption(frame: Image, text: str, colour: tuple[int, int, int] = YELLOW) -> Image:
    shown = frame.copy()
    cv2.putText(shown, text, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, colour, 2)
    return shown


# pooltrace intrinsics


def _parse_pattern(text: str) -> tuple[int, int]:
    columns, rows = text.lower().split("x")
    return int(columns), int(rows)


def _grab_board_views(camera: Camera, pattern: tuple[int, int]) -> list[Image]:
    views: list[Image] = []
    window = "pooltrace intrinsics: space grabs a view, enter calibrates, esc quits"
    while True:
        frame = camera.read()
        corners = find_board(frame, pattern)
        shown = frame.copy()
        if corners is not None:
            cv2.drawChessboardCorners(
                shown, pattern, corners.astype(np.float32).reshape(-1, 1, 2), patternWasFound=True
            )
        cv2.imshow(window, _caption(shown, f"views: {len(views)} (need {MIN_VIEWS}+)"))
        key = _key()
        if key == KEY_SPACE and corners is not None:
            views.append(frame)
        elif key in KEY_ENTER and len(views) >= MIN_VIEWS:
            return views
        elif key == KEY_ESCAPE:
            return []


def cmd_intrinsics(args: argparse.Namespace) -> int:
    pattern = _parse_pattern(args.pattern)
    if args.images is not None:
        paths = sorted(Path(args.images).glob("*"))
        images = [image for path in paths if (image := cv2.imread(str(path))) is not None]
        views = [np.asarray(image, dtype=np.uint8) for image in images]
    else:
        with Camera(args.camera) as camera:
            views = _grab_board_views(camera, pattern)
        cv2.destroyAllWindows()
        if not views:
            log.info("cancelled")
            return 1
    intrinsics = calibrate(views, pattern, args.square_mm)
    calib.save_intrinsics(intrinsics, Path(args.out))
    log.info(
        "saved intrinsics to %s (fx=%.1f fy=%.1f, rms %.3f px)",
        args.out,
        intrinsics.fx,
        intrinsics.fy,
        intrinsics.rms_error,
    )
    return 0


# pooltrace calibrate


def _pick_corners(frame: Image) -> FloatArray | None:
    picker = CornerPicker()
    window = "pooltrace: click the 4 playfield corners (right click undoes, enter accepts)"
    cv2.namedWindow(window)
    cv2.setMouseCallback(window, picker.on_mouse)
    while True:
        shown = frame.copy()
        for x, y in picker.points:
            cv2.circle(shown, (round(x), round(y)), 6, RED, 2)
        if picker.done:
            shown = _draw_outline(shown, picker.corners(), GREEN)
        cv2.imshow(window, shown)
        key = _key()
        if key in KEY_ENTER and picker.done:
            cv2.destroyWindow(window)
            return picker.corners()
        if key == KEY_ESCAPE:
            cv2.destroyWindow(window)
            return None


def _find_corners(camera: Camera) -> tuple[FloatArray, calib.CornerSource] | None:
    window = "pooltrace: enter accepts, m picks corners by hand, r retries, esc quits"
    while True:
        frame = camera.read()
        detection = detect_playfield(frame)
        if detection.corners is not None:
            colour = GREEN if detection.confident else RED
            shown = _draw_outline(frame, detection.corners, colour)
        else:
            shown = frame
        text = f"confidence {detection.confidence:.2f}: {detection.reason}"
        cv2.imshow(window, _caption(shown, text))
        key = cv2.waitKey(0) & 0xFF
        if key in KEY_ENTER and detection.corners is not None and detection.confident:
            cv2.destroyWindow(window)
            return detection.corners, calib.CornerSource.AUTO
        if key == ord("m"):
            cv2.destroyWindow(window)
            corners = _pick_corners(frame)
            return None if corners is None else (corners, calib.CornerSource.MANUAL)
        if key == KEY_ESCAPE:
            return None


def _estimate_size(frame: Image, corners: FloatArray, intrinsics: Intrinsics) -> TableSize | None:
    """Snap the table size from the cue ball, measured in a normalised top-down view."""
    oriented = orient_corners(corners, intrinsics)
    length_units = 2000.0
    width_units = length_units / PLAYFIELD_ASPECT
    view = top_down(
        frame, homography(oriented, length_units, width_units), (length_units, width_units), 1.0
    )
    diameter = cue_ball_diameter_px(view)
    if diameter is None:
        return None
    return snap_table_size(playfield_length_mm(length_units, diameter))


def _confirm_size(frame: Image, guess: TableSize | None) -> TableSize | None:
    window = "pooltrace: table size (7/8/9 to change, enter accepts, esc quits)"
    size = guess
    while True:
        text = f"table: {size.name}" if size else "table size unknown: press 7, 8 or 9"
        cv2.imshow(window, _caption(frame, text))
        key = _key()
        if key in SIZE_KEYS:
            size = SIZE_KEYS[key]
        elif key in KEY_ENTER and size is not None:
            cv2.destroyWindow(window)
            return size
        elif key == KEY_ESCAPE:
            cv2.destroyWindow(window)
            return None


def cmd_calibrate(args: argparse.Namespace) -> int:
    intrinsics = calib.load_intrinsics(Path(args.intrinsics))
    with Camera(args.camera, *intrinsics.image_size) as camera:
        found = _find_corners(camera)
        if found is None:
            log.info("cancelled")
            return 1
        corners, source = found
        frame = camera.read()
    size = _confirm_size(frame, _estimate_size(frame, corners, intrinsics))
    cv2.destroyAllWindows()
    if size is None:
        log.info("cancelled")
        return 1
    result = calib.build_calibration(corners, intrinsics, size, source)
    calib.save_calibration(result, Path(args.out))
    log.info(
        "saved %s calibration to %s: %s table, camera %.0f mm above the cloth, tilt %.1f deg",
        source.value,
        args.out,
        size.name,
        result.pose.height_mm,
        result.pose.tilt_deg,
    )
    return 0


# pooltrace run


def cmd_run(args: argparse.Namespace) -> int:
    calibration = calib.load_calibration(Path(args.calibration))
    table_mm = (calibration.table.length_mm, calibration.table.width_mm)
    with Camera(args.camera, *calibration.intrinsics.image_size) as camera:
        drift = calib.check_drift(calibration, camera.read())
        log.info("drift check: %s (%s)", drift.status.value, drift.reason)
        warning = ""
        if drift.status is not calib.DriftStatus.OK:
            warning = f"drift check {drift.status.value}: {drift.reason}; run pooltrace calibrate"
        for frame in camera.frames():
            shown = _draw_outline(frame, calibration.image_corners, GREEN)
            if warning:
                shown = _caption(shown, warning, RED)
            cv2.imshow("pooltrace: camera (q quits)", shown)
            view = top_down(frame, calibration.image_to_table, table_mm, TOP_DOWN_PX_PER_MM)
            cv2.imshow("pooltrace: top-down", view)
            if _key() in (ord("q"), KEY_ESCAPE):
                break
    cv2.destroyAllWindows()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pooltrace", description=__doc__)
    parser.add_argument("--camera", type=int, default=0, help="webcam index (default 0)")
    commands = parser.add_subparsers(dest="command", required=True)

    intrinsics = commands.add_parser("intrinsics", help="calibrate the camera with a checkerboard")
    intrinsics.add_argument("--pattern", default="9x6", help="inner corners, columns x rows")
    intrinsics.add_argument("--square-mm", type=float, default=25.0, help="square size in mm")
    intrinsics.add_argument("--images", help="folder of checkerboard images instead of the camera")
    intrinsics.add_argument("--out", default="intrinsics.json")
    intrinsics.set_defaults(handler=cmd_intrinsics)

    calibrate_cmd = commands.add_parser("calibrate", help="calibrate the table")
    calibrate_cmd.add_argument("--intrinsics", default="intrinsics.json")
    calibrate_cmd.add_argument("--out", default="calibration.json")
    calibrate_cmd.set_defaults(handler=cmd_calibrate)

    run = commands.add_parser("run", help="show the live feed and the top-down view")
    run.add_argument("--calibration", default="calibration.json")
    run.set_defaults(handler=cmd_run)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = build_parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except (CameraError, calib.CalibrationFileError, FileNotFoundError, ValueError) as error:
        log.error("error: %s", error)  # noqa: TRY400 - a message, not a traceback, for users
        return 1


if __name__ == "__main__":
    sys.exit(main())
