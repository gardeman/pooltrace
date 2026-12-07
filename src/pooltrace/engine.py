"""The live pipeline in its own thread, for ``pooltrace serve`` (ADR-0011).

The engine owns the frame source (a webcam or a clip), the calibration, the followers,
the shot model with its settings, the manual aim and any recording. It processes frames
in a background thread and publishes each result as an immutable
:class:`~pooltrace.state.Snapshot`; readers never block it. Requests from clients are
queued and run in the engine's thread between frames, so the pipeline's objects are only
ever touched by that thread.
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import threading
import time
from collections import deque
from concurrent.futures import Future
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

import cv2
import numpy as np

from pooltrace import calibration as calib
from pooltrace.aim import ManualAim
from pooltrace.capture import Camera, CameraError, Recorder
from pooltrace.cue import DEFAULT_ELEVATION_DEG
from pooltrace.profile import ProfileError, default_profile, load_profile, size_mismatch
from pooltrace.shot import GeometricPredictor, Predictor, ShotFollower, shot_overlay
from pooltrace.simulation import (
    DEFAULT_SPEED_MM_S,
    MAX_SPEED_MM_S,
    MAX_TIP_OFFSET,
    MIN_SPEED_MM_S,
    PhysicalPredictor,
    ShotSettings,
    Simulator,
)
from pooltrace.state import Snapshot
from pooltrace.tracking import BallFollower

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from pooltrace.profile import TableProfile
    from pooltrace.table import TableSize
    from pooltrace.types import FloatArray, Image

log = logging.getLogger("pooltrace")

T = TypeVar("T")
TIMING_WINDOW = 600
"""Frame times and latencies are summarised over this many recent frames."""
COMMAND_TIMEOUT_S = 120.0
"""Longest a client waits for the engine to run its request (a model change warms up)."""
IDLE_WAIT_S = 0.05
MODELS = ("physical", "geometric")


class EngineError(RuntimeError):
    """A request the engine cannot carry out, with a message for the client."""


def data_path(data_dir: Path, name: str) -> Path:
    """``name`` inside ``data_dir``, refused if it is absolute or climbs out with ``..``
    (ADR-0011). Symbolic links the owner put in the data directory are followed, so clips
    kept elsewhere can be linked in; clients cannot create links."""
    root = _root(data_dir)
    path = Path(os.path.normpath(root / name))
    if Path(name).is_absolute() or not path.is_relative_to(root):
        msg = f"{name!r} is outside the data directory"
        raise EngineError(msg)
    return path


def data_name(data_dir: Path, path: Path) -> str:
    """How a path inside the data directory is named to clients. ``path`` may be relative
    when ``data_dir`` is (the default ``.``), as ``data_dir.glob`` then yields."""
    return Path(os.path.normpath(path.absolute())).relative_to(_root(data_dir)).as_posix()


def _root(data_dir: Path) -> Path:
    return Path(os.path.normpath(data_dir.absolute()))


CAMERA_INDEXES = range(10)
"""Webcam indexes ``GET /api/cameras`` tries (ADR-0013)."""


def probe_camera(index: int) -> tuple[int, int] | None:
    """The frame size of webcam ``index`` if it opens and delivers a frame, else None."""
    capture = cv2.VideoCapture(index)
    try:
        if not capture.isOpened():
            return None
        ok, frame = capture.read()
        return (int(frame.shape[1]), int(frame.shape[0])) if ok else None
    finally:
        capture.release()


def list_cameras(in_use: int | None) -> list[dict[str, Any]]:
    """Every webcam that opens, and the one the engine reads, without opening it twice."""
    found: list[dict[str, Any]] = []
    for index in CAMERA_INDEXES:
        if index == in_use:
            found.append({"index": index, "in_use": True, "size": None})
        elif (size := probe_camera(index)) is not None:
            found.append({"index": index, "in_use": False, "size": list(size)})
    return found


def load_table_profile(path: Path | None, table: TableSize) -> TableProfile:
    """The table profile to play on, refused when it describes another size of table."""
    profile = default_profile() if path is None else load_profile(path)
    problem = size_mismatch(profile, table)
    if problem is not None:
        raise ProfileError(problem)
    log.info(
        "table profile '%s' (%s): rolling resistance %g, cushion restitution %g",
        profile.name, path or "default", profile.rolling_resistance, profile.cushion_restitution,
    )  # fmt: skip
    return profile


def make_predictor(table: TableSize, model: str, profile_path: Path | None) -> Predictor:
    """The shot model: pooltool on a table profile (ADR-0009, ADR-0010), warmed up, or the
    geometric one (ADR-0006)."""
    if model == "geometric":
        return GeometricPredictor(table)
    profile = load_table_profile(profile_path, table)
    log.info("warming up the physics (about 20 s the first time after installing)")
    simulator = Simulator(profile)
    log.info("physics ready in %.1f s", simulator.warm_up())
    return PhysicalPredictor(simulator)


@dataclass(frozen=True)
class Settings:
    """What a client can change about the live prediction."""

    model: str = "physical"
    profile: str | None = None
    """A profile in the data directory, or None for the shipped default."""
    cue_elevation_deg: float = DEFAULT_ELEVATION_DEG
    speed_mm_s: float = DEFAULT_SPEED_MM_S
    follow: float = 0.0
    side: float = 0.0

    def checked(self) -> Settings:
        if self.model not in MODELS:
            msg = f"unknown model {self.model!r}; expected one of {', '.join(MODELS)}"
            raise EngineError(msg)
        if not MIN_SPEED_MM_S <= self.speed_mm_s <= MAX_SPEED_MM_S:
            msg = f"speed must be {MIN_SPEED_MM_S:g}-{MAX_SPEED_MM_S:g} mm/s"
            raise EngineError(msg)
        if max(abs(self.follow), abs(self.side)) > MAX_TIP_OFFSET:
            msg = f"follow and side must be within +-{MAX_TIP_OFFSET:g} ball radii"
            raise EngineError(msg)
        if not 0.0 <= self.cue_elevation_deg <= 45.0:  # noqa: PLR2004 - a sane cue
            msg = "cue elevation must be 0-45 degrees"
            raise EngineError(msg)
        return self

    @property
    def shot(self) -> ShotSettings:
        return ShotSettings(self.speed_mm_s, follow=self.follow, side=self.side)


@dataclass(frozen=True)
class Source:
    """Where frames come from: a webcam by index, or a clip in the data directory."""

    camera: int | None = None
    video: str | None = None
    loop: bool = False

    def describe(self) -> str:
        return f"camera {self.camera}" if self.video is None else f"clip {self.video}"


@dataclass
class _Pipeline:
    balls: BallFollower
    shots: ShotFollower
    predictor: Predictor


class Engine:
    """Runs the live pipeline in a background thread and publishes snapshots."""

    def __init__(
        self,
        data_dir: Path,
        source: Source,
        calibration_file: str | None = "calibration.json",
        settings: Settings | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.source = source
        self.settings = (settings or Settings()).checked()
        self.settings_version = 0
        """Goes up with every settings change; sent with every state message (ADR-0013)."""
        self.calibration: calib.Calibration | None = None
        self.calibration_file: str | None = None
        self.drift = ""
        self.aim = ManualAim()
        self.recorder: Recorder | None = None
        self.state = "starting"
        self.error = ""
        self._initial_calibration = calibration_file
        self._camera_type = Camera
        """The frame source class, fixed when the engine is made (tests give some a fake)."""
        self._camera: Camera | None = None
        self._pipeline: _Pipeline | None = None
        self._commands: queue.Queue[tuple[Callable[[], Any], Future[Any]]] = queue.Queue()
        self._latest: Snapshot | None = None
        self._published = threading.Condition()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="pooltrace-engine", daemon=True)
        self._frame_ms: deque[float] = deque(maxlen=TIMING_WINDOW)
        self._latency_ms: deque[float] = deque(maxlen=TIMING_WINDOW)
        self._captured: deque[float] = deque(maxlen=TIMING_WINDOW)
        self._frames = 0
        self.fps = 0.0
        """The frame rate the source delivers (clips: as encoded)."""

    # Lifecycle and reading, from any thread.

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=10.0)

    def latest(self) -> Snapshot | None:
        return self._latest

    def wait_for(self, after: int, timeout: float = 1.0) -> Snapshot | None:
        """The first snapshot newer than frame ``after``, or None after ``timeout``."""
        with self._published:
            self._published.wait_for(
                lambda: self._latest is not None and self._latest.frame > after, timeout
            )
            latest = self._latest
        return latest if latest is not None and latest.frame > after else None

    def call(self, request: Callable[[], T], timeout: float = COMMAND_TIMEOUT_S) -> T:
        """Run ``request`` in the engine's thread between frames and return its result."""
        if not self._thread.is_alive():
            return request()
        future: Future[T] = Future()
        self._commands.put((request, future))
        return future.result(timeout)

    def timing(self) -> dict[str, Any]:
        frame_ms, latency_ms = list(self._frame_ms), list(self._latency_ms)
        captured = list(self._captured)
        rate = (len(captured) - 1) / (captured[-1] - captured[0]) if len(captured) > 2 else 0.0  # noqa: PLR2004
        return {
            "frames": self._frames,
            "window": len(frame_ms),
            "frame_ms_median": _percentile(frame_ms, 50),
            "frame_ms_p95": _percentile(frame_ms, 95),
            "latency_ms_median": _percentile(latency_ms, 50),
            "latency_ms_p95": _percentile(latency_ms, 95),
            "processed_fps": round(rate, 2),
        }

    def status(self) -> dict[str, Any]:
        latest = self._latest
        return {
            "state": self.state,
            "error": self.error,
            "source": asdict(self.source),
            "source_fps": round(self.fps, 2),
            "frame": latest.frame if latest is not None else None,
            "image_size": list(latest.image.shape[1::-1]) if latest is not None else None,
            "calibrated": self.calibration is not None,
            "calibration_file": self.calibration_file,
            "table": self.calibration.table.name if self.calibration is not None else None,
            "drift": self.drift,
            "settings": asdict(self.settings),
            "shot_settings": self.settings.shot.describe(),
            "recording": self.recording_status(),
            "timing": self.timing(),
        }

    def recording_status(self) -> dict[str, Any] | None:
        recorder = self.recorder
        if recorder is None:
            return None
        return {
            "path": data_name(self.data_dir, recorder.path),
            "seconds": round(recorder.seconds, 2),
            "stills": recorder.stills_saved,
        }

    # Requests: call these through ``call`` from other threads.

    def set_settings(self, **changes: Any) -> Settings:
        new = replace(self.settings, **changes).checked()
        rebuild = (new.model, new.profile, new.cue_elevation_deg) != (
            self.settings.model, self.settings.profile, self.settings.cue_elevation_deg
        )  # fmt: skip
        if rebuild and self.calibration is not None:
            self._pipeline = self._build(self.calibration, new)
        self.settings = new
        self.settings_version += 1
        if self._pipeline is not None and isinstance(self._pipeline.predictor, PhysicalPredictor):
            self._pipeline.predictor.settings = new.shot
        return new

    def set_aim(self, point_mm: FloatArray | None) -> None:
        if point_mm is None:
            self.aim.clear()
        else:
            self.aim.press(point_mm)
            self.aim.release()

    def set_source(self, source: Source) -> None:
        if source.video is not None:
            data_path(self.data_dir, source.video)  # refuse paths outside first
        self._close_source()
        self.source = source
        try:
            self._open_source()
        except CameraError as error:
            self.state, self.error = "failed", str(error)
            raise EngineError(str(error)) from error

    def use_calibration(self, name: str, calibration: calib.Calibration | None = None) -> None:
        """Play with this calibration (loaded from ``name`` unless given), rebuilding the
        pipeline; the previous one stays if the new one cannot be used."""
        path = data_path(self.data_dir, name)
        loaded = calibration or calib.load_calibration(path)
        pipeline = self._build(loaded, self.settings)
        self.calibration, self.calibration_file, self._pipeline = loaded, name, pipeline
        self.drift = ""
        latest = self._latest
        if latest is not None:
            self._check_drift(latest.image)

    def start_recording(self, name: str) -> dict[str, Any]:
        if self.recorder is not None:
            msg = "already recording"
            raise EngineError(msg)
        path = data_path(self.data_dir, name)
        fps = self.fps if self.source.video is not None else self.timing()["processed_fps"]
        self.recorder = Recorder(path, float(max(1, round(fps or self.fps or 30.0))))
        log.info("recording to %s at %.0f fps", path, self.recorder.fps)
        status = self.recording_status()
        assert status is not None  # noqa: S101 - just started
        return status

    def stop_recording(self) -> dict[str, Any]:
        if self.recorder is None:
            msg = "not recording"
            raise EngineError(msg)
        status = self.recording_status()
        assert status is not None  # noqa: S101 - checked above
        status["frames_repeated"] = self.recorder.frames_repeated
        status["frames_skipped"] = self.recorder.frames_skipped
        self.recorder.close()
        self.recorder = None
        return status

    def current_image(self) -> Image:
        latest = self._latest
        if latest is None:
            msg = "no frame yet"
            raise EngineError(msg)
        return latest.image

    # The engine's thread.

    def _run(self) -> None:
        try:
            self._setup()
            if self.state != "failed":
                self.state = "running" if self._camera is not None else "idle"
            self._loop()
        except Exception as error:  # a failed engine reports why instead of vanishing
            log.exception("the engine stopped")
            self.state, self.error = "failed", str(error)
        finally:
            self._close_source()
            if self.recorder is not None:
                self.recorder.close()
                self.recorder = None
            self._fail_pending()

    def _setup(self) -> None:
        name = self._initial_calibration
        if name is not None and data_path(self.data_dir, name).exists():
            self.use_calibration(name)
        elif name is not None:
            log.info("no %s in %s yet; calibrate through the API", name, self.data_dir)
        try:
            self._open_source()
        except CameraError as error:  # stay up and idle, so a source can be chosen through the API
            log.warning("%s", error)
            self.state, self.error = "failed", str(error)

    def _loop(self) -> None:
        frames: Iterator[Image] | None = None
        start = time.monotonic()
        index = 0
        while not self._stop.is_set():
            camera = self._camera
            if camera is None:
                self._serve_commands(IDLE_WAIT_S)
                frames = None
                continue
            if frames is None:
                frames, start, index = camera.frames(), time.monotonic(), 0
            if self.source.video is not None:  # play a clip at its own frame rate
                self._serve_commands(max(0.0, start + index / self.fps - time.monotonic()))
            else:
                self._serve_commands(0.0)
            if self._camera is not camera:  # the source changed
                frames = None
                continue
            try:
                frame = next(frames)
            except StopIteration:
                self._clip_ended()
                frames = None
                continue
            except CameraError as error:
                self.state, self.error = "failed", str(error)
                self._close_source()
                continue
            timestamp = (
                index / self.fps if self.source.video is not None else time.monotonic() - start
            )
            self._process(frame, timestamp)
            index += 1

    def _clip_ended(self) -> None:
        if self.source.loop:
            self._close_source()
            self._open_source()
            if self.calibration is not None:  # a new pass starts tracking afresh
                self._pipeline = self._build(self.calibration, self.settings)
        else:
            self.state = "ended"
            self._close_source()

    def _process(self, frame: Image, timestamp: float) -> None:
        captured, captured_epoch = time.monotonic(), time.time()
        if self.recorder is not None:
            self.recorder.write(frame, captured if self.source.video is None else None)
        table = view = overlay = None
        work_start = time.monotonic()
        pipeline = self._pipeline
        if pipeline is not None and self.calibration is not None:
            table = pipeline.balls.update(frame, timestamp)
            view = pipeline.shots.update(frame, table, timestamp)
            overlay = shot_overlay(view, self.aim, self.calibration.table, pipeline.predictor)
        published = time.monotonic()
        number = (self._latest.frame + 1) if self._latest is not None else 0
        snapshot = Snapshot(
            number, captured, published, captured_epoch, frame, table, view, overlay,
            settings={**asdict(self.settings), "shot": self.settings.shot.describe()},
            settings_version=self.settings_version,
        )  # fmt: skip
        with self._published:
            self._latest = snapshot
            self._published.notify_all()
        if self.calibration is not None and not self.drift:
            self._check_drift(frame)
        self._frames += 1
        self._frame_ms.append((published - work_start) * 1000.0)
        self._latency_ms.append(snapshot.latency_ms)
        self._captured.append(captured)

    def _serve_commands(self, wait_s: float) -> None:
        """Run queued requests, waiting up to ``wait_s`` for the first."""
        deadline = time.monotonic() + wait_s
        while True:
            remaining = deadline - time.monotonic()
            try:
                request, future = self._commands.get(timeout=max(0.0, remaining))
            except queue.Empty:
                return
            if future.set_running_or_notify_cancel():
                try:
                    future.set_result(request())
                except Exception as error:  # noqa: BLE001 - handed to the caller
                    future.set_exception(error)
            if self._stop.is_set():
                return

    def _fail_pending(self) -> None:
        while True:
            try:
                _, future = self._commands.get_nowait()
            except queue.Empty:
                return
            with contextlib.suppress(Exception):
                future.set_exception(EngineError("the engine has stopped"))

    def _open_source(self) -> None:
        size = self.calibration.intrinsics.image_size if self.calibration is not None else None
        if self.source.video is not None:
            camera = self._camera_type(str(data_path(self.data_dir, self.source.video)))
        elif self.source.camera is not None:
            camera = self._camera_type(self.source.camera, *(size or (None, None)))
        else:
            return
        self._camera, self.fps, self.state, self.error = camera, camera.fps, "running", ""
        log.info("reading %s at %.1f fps", self.source.describe(), self.fps)

    def _close_source(self) -> None:
        if self._camera is not None:
            self._camera.close()
            self._camera = None

    def _build(self, calibration: calib.Calibration, settings: Settings) -> _Pipeline:
        profile = None if settings.profile is None else data_path(self.data_dir, settings.profile)
        predictor = make_predictor(calibration.table, settings.model, profile)
        if isinstance(predictor, PhysicalPredictor):
            predictor.settings = settings.shot
        return _Pipeline(
            BallFollower(calibration),
            ShotFollower(calibration, settings.cue_elevation_deg),
            predictor,
        )

    def _check_drift(self, frame: Image) -> None:
        assert self.calibration is not None  # noqa: S101 - only called when calibrated
        result = calib.check_drift(self.calibration, frame)
        self.drift = f"{result.status.value}: {result.reason}"
        log.info("drift check: %s", self.drift)


def _percentile(values: list[float], q: float) -> float | None:
    return round(float(np.percentile(values, q)), 2) if values else None
