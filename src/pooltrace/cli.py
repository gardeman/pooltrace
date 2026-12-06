"""Command-line entry point: ``pooltrace intrinsics | calibrate | run | record | replay |
measure-table | serve`` (ADR-0004, ADR-0011).

This is the thin GUI shell around the calibration core: windows and key handling only.
Frame capture (``capture``) and live-view rendering (``live``) are tested separately.
"""

from __future__ import annotations

import argparse
import contextlib
import itertools
import logging
import os
import socket
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

import cv2
import numpy as np
import uvicorn

from pooltrace import calibration as calib
from pooltrace import jobs as jobs_mod
from pooltrace.aim import ManualAim, cue_ball
from pooltrace.capture import Camera, CameraError, Recorder, RecordingError, measure_fps
from pooltrace.cue import DEFAULT_ELEVATION_DEG
from pooltrace.engine import Engine, Settings, Source, load_table_profile, make_predictor
from pooltrace.intrinsics import MIN_VIEWS, calibrate, find_board
from pooltrace.live import (
    GREEN,
    RED,
    TOP_DOWN_PX_PER_MM,
    add_shot_overlay,
    caption,
    draw_outline,
    render_live_views,
)
from pooltrace.manual import CornerPicker
from pooltrace.outline import detect_playfield
from pooltrace.pose import table_point_at_height
from pooltrace.server import create_app, new_token
from pooltrace.setup import estimate_size
from pooltrace.shot import Predictor, ShotFollower, shot_overlay
from pooltrace.simulation import PhysicalPredictor
from pooltrace.table import (
    STANDARD_SIZES,
    TableSize,
)
from pooltrace.tracking import BallFollower

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pooltrace.profile import TableProfile
    from pooltrace.types import FloatArray, Image

log = logging.getLogger("pooltrace")

KEY_ENTER = (13, 10)
KEY_ESCAPE = 27
KEY_SPACE = 32
WAIT_MS = 30
WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
"""Where ``pnpm build`` in ``web/`` writes the app (ADR-0013)."""
MEASURE_FOV_DEG = 70.0
"""The assumed field of view of the test clips' camera (as in tests/data/m1-shots.json)."""
RECORD_WAIT_MS = 1
"""Recording waits as little as possible for keys, so no camera frames are dropped."""
SIZE_KEYS = {ord(size.name[0]): size for size in STANDARD_SIZES}
"""Keys 7, 8 and 9 pick a table size."""
TOP_DOWN_WINDOW = "pooltrace: top-down"


def _key(wait_ms: int = WAIT_MS) -> int:
    return cv2.waitKey(wait_ms) & 0xFF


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
        status = f"views: {len(views)} (need {MIN_VIEWS}+)"
        if corners is None:
            columns, rows = pattern
            status += f" - no {columns}x{rows} checkerboard in view"
        cv2.imshow(window, caption(shown, status))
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
            shown = draw_outline(shown, picker.corners(), GREEN)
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
            shown = draw_outline(frame, detection.corners, colour)
        else:
            shown = frame
        text = f"confidence {detection.confidence:.2f}: {detection.reason}"
        cv2.imshow(window, caption(shown, text))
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


def _confirm_size(frame: Image, guess: TableSize | None) -> TableSize | None:
    window = "pooltrace: table size (7/8/9 to change, enter accepts, esc quits)"
    size = guess
    while True:
        text = f"table: {size.name}" if size else "table size unknown: press 7, 8 or 9"
        cv2.imshow(window, caption(frame, text))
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
    size = _confirm_size(frame, estimate_size(frame, corners, intrinsics))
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
    live = args.video is None
    source: int | str = args.camera if live else args.video
    with Camera(source, *calibration.intrinsics.image_size) as camera:
        recorder = None
        if args.record:
            recorder = Recorder(Path(args.record), _clip_fps(camera) if live else camera.fps)
        try:
            followers = (
                None
                if args.no_balls
                else (
                    BallFollower(calibration),
                    ShotFollower(calibration, args.cue_elevation),
                    _predictor(calibration.table, args.model, args.profile),
                )
            )
            _run_live(camera, calibration, recorder, followers, timed=live)
        finally:
            if recorder is not None:
                recorder.close()
                _log_recording(recorder)
    cv2.destroyAllWindows()
    return 0


def _run_live(
    camera: Camera,
    calibration: calib.Calibration,
    recorder: Recorder | None,
    followers: tuple[BallFollower, ShotFollower, Predictor] | None,
    *,
    timed: bool,
) -> None:
    first = camera.read()
    drift = calib.check_drift(calibration, first)
    log.info("drift check: %s (%s)", drift.status.value, drift.reason)
    warning = ""
    if drift.status is not calib.DriftStatus.OK:
        warning = f"drift check {drift.status.value}: {drift.reason}; run pooltrace calibrate"
    title = (
        "pooltrace: camera (s saves a still, q quits)"
        if recorder
        else "pooltrace: camera (q quits)"
    )
    aim = ManualAim()
    if followers is not None:
        _attach_aim(aim, title, calibration)
    start = time.monotonic()
    for index, frame in enumerate(itertools.chain([first], camera.frames())):
        now = time.monotonic()
        if recorder is not None:
            recorder.write(frame, now if timed else None)
        # A clip's frames are timed by their index, so playback speed does not matter.
        timestamp = now - start if timed else index / camera.fps
        state = view = None
        if followers is not None:
            state = followers[0].update(frame, timestamp)
            view = followers[1].update(frame, state, timestamp)
        views = render_live_views(frame, calibration, warning, state=state)
        if view is not None:
            assert followers is not None  # noqa: S101 - a view needs followers
            overlay = shot_overlay(view, aim, calibration.table, followers[2])
            views = add_shot_overlay(views, calibration, overlay)
        cv2.imshow(title, views[0])
        cv2.imshow(TOP_DOWN_WINDOW, views[1])
        key = _key(RECORD_WAIT_MS if recorder else WAIT_MS)
        cue = cue_ball(view.balls) if view is not None else None
        predictor = followers[2] if followers is not None else None
        if _on_key(key, aim, cue.position_mm if cue is not None else None, predictor):
            continue
        if key == ord("s") and recorder is not None:
            log.info("saved still %s", recorder.save_still(frame))
        elif key in (ord("q"), KEY_ESCAPE):
            break


def _on_key(
    key: int, aim: ManualAim, cue_mm: FloatArray | None, predictor: Predictor | None
) -> bool:
    """Apply an aim or shot-settings key; return whether the key was one of them."""
    if aim.handle_key(key, cue_mm):
        return True
    if isinstance(predictor, PhysicalPredictor) and predictor.handle_key(key):
        log.info("shot settings: %s", predictor.describe())
        return True
    return False


def _predictor(table: TableSize, model: str, profile_path: str | None) -> Predictor:
    """The shot model for ``run`` (see ``engine.make_predictor``)."""
    return make_predictor(table, model, None if profile_path is None else Path(profile_path))


def _profile(path: str | None, table: TableSize) -> TableProfile:
    """The table profile to play on (see ``engine.load_table_profile``)."""
    return load_table_profile(None if path is None else Path(path), table)


def _attach_aim(aim: ManualAim, camera_window: str, calibration: calib.Calibration) -> None:
    """Let the mouse drag the aim point in the camera and top-down windows (ADR-0006)."""

    def from_camera(x: float, y: float) -> FloatArray:
        point = np.array([x, y], dtype=np.float64)
        return table_point_at_height(point, calibration.pose, calibration.intrinsics)

    def from_top_down(x: float, y: float) -> FloatArray:
        return np.array([x, y], dtype=np.float64) / TOP_DOWN_PX_PER_MM

    for window, to_table in ((camera_window, from_camera), (TOP_DOWN_WINDOW, from_top_down)):
        cv2.namedWindow(window)
        cv2.setMouseCallback(window, aim.mouse_callback(to_table))


# pooltrace replay


def cmd_replay(args: argparse.Namespace) -> int:
    options = jobs_mod.ReplayOptions(
        labels=Path(args.labels),
        elevation_deg=args.cue_elevation,
        model=args.model,
        profile=Path(args.profile) if args.profile else None,
        calibration=Path(args.calibration) if args.calibration else None,
        fov_deg=args.fov,
    )
    sys.stdout.write(jobs_mod.replay_clips([Path(clip) for clip in args.clips], options) + "\n")
    return 0


# pooltrace measure-table


def cmd_measure_table(args: argparse.Namespace) -> int:
    options = jobs_mod.MeasureOptions(
        out=Path(args.out),
        fov_deg=args.fov,
        table=args.table,
        name=args.name,
        base=Path(args.profile) if args.profile else None,
        calibration=Path(args.calibration) if args.calibration else None,
    )
    report, _ = jobs_mod.measure_clips([Path(clip) for clip in args.clips], options)
    sys.stdout.write(report + "\n")
    return 0


# pooltrace serve


def _inside(data_dir: Path, name: str | None, what: str) -> str | None:
    """``name`` as a path inside the data directory: relative names are relative to it,
    absolute ones must lie in it."""
    if name is None:
        return None
    root = Path(os.path.normpath(data_dir.absolute()))
    path = Path(os.path.normpath(root / name))
    if not path.is_relative_to(root):
        msg = f"the {what} {name} must be inside the data directory {data_dir}"
        raise ValueError(msg)
    return path.relative_to(root).as_posix()


def _addresses() -> list[str]:
    """This computer's addresses on the local network, best guess first."""
    found = []
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))  # TEST-NET: picks the outgoing interface, sends nothing
        found.append(probe.getsockname()[0])
    with contextlib.suppress(OSError):
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    return list(dict.fromkeys(a for a in found if not a.startswith("127.")))


def cmd_serve(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    video = _inside(data_dir, args.video, "clip")
    source = Source(camera=None if video else args.camera, video=video, loop=args.loop)
    settings = Settings(
        model=args.model,
        profile=_inside(data_dir, args.profile, "profile"),
        cue_elevation_deg=args.cue_elevation,
    )
    token = args.token or os.environ.get("POOLTRACE_TOKEN") or new_token()
    engine = Engine(data_dir, source, _inside(data_dir, args.calibration, "calibration"), settings)
    engine.start()
    hosts = _addresses() if args.host in ("0.0.0.0", "::") else [args.host]  # noqa: S104 - all interfaces, on purpose
    sys.stdout.write(
        f"pooltrace serve: {source.describe()}, data directory {data_dir.absolute()}\n"
    )
    sys.stdout.write(f"access token: {token}\n")
    for host in [*hosts, "127.0.0.1"]:
        sys.stdout.write(f"  http://{host}:{args.port}/?token={token}\n")
    sys.stdout.write(f"API schema: http://127.0.0.1:{args.port}/docs?token={token}\n")
    sys.stdout.flush()
    try:
        web_dir = Path(args.web_dir) if args.web_dir else WEB_DIST
        app = create_app(engine, token, web_dir=web_dir)
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    finally:
        engine.stop()
    return 0


# pooltrace record


def _recording_size(intrinsics_path: Path) -> tuple[int | None, int | None]:
    """The calibrated image size, so clips match the calibration, or the camera default."""
    if not intrinsics_path.exists():
        log.info("no %s; recording at the camera's default size", intrinsics_path)
        return None, None
    return calib.load_intrinsics(intrinsics_path).image_size


def _clip_fps(camera: Camera) -> float:
    """The frame rate the webcam actually delivers, rounded, for the clip."""
    log.info("measuring the camera's frame rate...")
    measured = measure_fps(camera.frames())
    log.info("camera delivers %.1f fps (reports %.1f)", measured, camera.fps)
    return float(max(1, round(measured)))


def _log_recording(recorder: Recorder) -> None:
    log.info(
        "recorded %.1f s to %s (%s, %.0f fps; %d frames repeated, %d skipped to keep real time)",
        recorder.seconds,
        recorder.path,
        recorder.codec or "nothing written",
        recorder.fps,
        recorder.frames_repeated,
        recorder.frames_skipped,
    )


def cmd_record(args: argparse.Namespace) -> int:
    width, height = _recording_size(Path(args.intrinsics))
    window = "pooltrace record: s saves a still, q stops"
    with Camera(args.camera, width, height) as camera:
        with Recorder(Path(args.out), _clip_fps(camera)) as rec:
            for frame in camera.frames():
                rec.write(frame, time.monotonic())
                status = f"REC {rec.seconds:5.1f} s   stills: {rec.stills_saved}"
                cv2.imshow(window, caption(frame, status, RED))
                key = _key(RECORD_WAIT_MS)
                if key == ord("s"):
                    log.info("saved still %s", rec.save_still(frame))
                elif key in (ord("q"), KEY_ESCAPE) or (
                    args.seconds and rec.seconds >= args.seconds
                ):
                    break
        _log_recording(rec)
    cv2.destroyAllWindows()
    return 0


def _add_model_argument(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--model",
        choices=("physical", "geometric"),
        default="physical",
        help="shot model: pooltool physics (default) or the geometric v1 model",
    )
    _add_profile_argument(command, "table profile for the physics (default: the shipped 7 ft)")


def _add_profile_argument(command: argparse.ArgumentParser, text: str) -> None:
    command.add_argument("--profile", metavar="PATH", help=text)


def _add_serve_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    serve = commands.add_parser(
        "serve",
        help="run headless and serve the API, live state and video on the local network",
    )
    serve.add_argument(
        "--data-dir", default=".", help="clips, profiles and calibrations (default .)"
    )
    serve.add_argument(
        "--video", help="play a clip (relative to the data directory) instead of the webcam"
    )
    serve.add_argument("--loop", action="store_true", help="play the clip again when it ends")
    serve.add_argument(
        "--calibration", default="calibration.json", help="table calibration in the data directory"
    )
    serve.add_argument("--host", default="0.0.0.0", help="address to listen on (default: all)")  # noqa: S104 - the local network, by design
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--token", help="access token (default: $POOLTRACE_TOKEN or a new one)")
    serve.add_argument(
        "--web-dir",
        help="the built web app to serve at / (default: web/dist of the source tree)",
    )
    serve.add_argument("--cue-elevation", type=float, default=DEFAULT_ELEVATION_DEG, metavar="DEG")
    _add_model_argument(serve)
    serve.set_defaults(handler=cmd_serve)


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
    run.add_argument("--video", help="play a recorded video file instead of the webcam")
    run.add_argument(
        "--no-balls", action="store_true", help="only show the calibrated views (M0), no balls"
    )
    run.add_argument("--record", help="also save the raw frames to this clip (.mp4 or .avi)")
    run.add_argument(
        "--cue-elevation",
        type=float,
        default=DEFAULT_ELEVATION_DEG,
        metavar="DEG",
        help=f"assumed cue elevation above horizontal (default {DEFAULT_ELEVATION_DEG:g})",
    )
    _add_model_argument(run)
    run.set_defaults(handler=cmd_run)

    replay_cmd = commands.add_parser(
        "replay", help="replay recorded clips through the pipeline and score labelled shots"
    )
    replay_cmd.add_argument("clips", nargs="+", help="clips to replay")
    replay_cmd.add_argument("--labels", required=True, help="shot labels (JSON)")
    replay_cmd.add_argument(
        "--calibration", help="calibration file (default: from each clip's first frame)"
    )
    replay_cmd.add_argument(
        "--fov", type=float, help="assumed horizontal field of view without a calibration file"
    )
    replay_cmd.add_argument(
        "--cue-elevation", type=float, default=DEFAULT_ELEVATION_DEG, metavar="DEG"
    )
    _add_model_argument(replay_cmd)
    replay_cmd.set_defaults(handler=cmd_replay)

    measure_cmd = commands.add_parser(
        "measure-table",
        help="measure the cloth's rolling resistance and the cushions' bounce from clips",
    )
    measure_cmd.add_argument(
        "clips", nargs="+", help="recorded clips of balls rolling and bouncing"
    )
    measure_cmd.add_argument("--out", required=True, help="table profile to write (TOML)")
    measure_cmd.add_argument("--name", help="the new profile's name (default: from --out)")
    _add_profile_argument(
        measure_cmd, "profile to start from: size, pockets and cushions (default: the shipped one)"
    )
    measure_cmd.add_argument(
        "--calibration", help="calibration file (default: from each clip's first frame)"
    )
    measure_cmd.add_argument(
        "--fov",
        type=float,
        default=MEASURE_FOV_DEG,
        help=f"assumed field of view without a calibration (default {MEASURE_FOV_DEG:g})",
    )
    measure_cmd.add_argument(
        "--table",
        choices=[size.name for size in STANDARD_SIZES],
        default="7ft",
        help="table size without a calibration file (default 7ft)",
    )
    measure_cmd.set_defaults(handler=cmd_measure_table)

    _add_serve_parser(commands)

    record = commands.add_parser("record", help="record a raw clip and stills from the webcam")
    record.add_argument("out", help="clip to write (.mp4 or .avi); stills are saved next to it")
    record.add_argument("--seconds", type=float, help="stop after this long (default: until q)")
    record.add_argument(
        "--intrinsics",
        default="intrinsics.json",
        help="record at this calibration's image size, if the file exists",
    )
    record.set_defaults(handler=cmd_record)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = build_parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except (
        CameraError,
        RecordingError,
        calib.CalibrationFileError,
        FileNotFoundError,
        ValueError,
    ) as error:
        log.error("error: %s", error)  # noqa: TRY400 - a message, not a traceback, for users
        return 1


if __name__ == "__main__":
    sys.exit(main())
