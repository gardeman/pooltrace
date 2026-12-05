"""``replay`` and ``measure-table`` as functions with progress, for the commands and as
background jobs of ``pooltrace serve`` (ADR-0011)."""

from __future__ import annotations

import itertools
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import cv2

from pooltrace import calibration as calib
from pooltrace import measure as measure_mod
from pooltrace import replay as replay_mod
from pooltrace.capture import Camera
from pooltrace.engine import make_predictor
from pooltrace.profile import (
    ProfileError,
    TableProfile,
    default_profile,
    load_profile,
    save_profile,
    size_mismatch,
)
from pooltrace.simulation import PhysicalPredictor

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence
    from pathlib import Path

    from pooltrace.shot import Predictor
    from pooltrace.types import Image

log = logging.getLogger("pooltrace")


def _no_progress(done: int, total: int) -> None:
    del done, total


def frame_count(clip: Path) -> int:
    capture = cv2.VideoCapture(str(clip))
    try:
        return max(0, int(capture.get(cv2.CAP_PROP_FRAME_COUNT)))
    finally:
        capture.release()


class _Counter:
    """Counts frames across clips and reports progress."""

    def __init__(self, clips: Sequence[Path], progress: Callable[[int, int], None]) -> None:
        self.total = sum(frame_count(clip) for clip in clips)
        self.done = 0
        self.progress = progress
        progress(0, self.total)

    def count(self, frames: Iterable[Image]) -> Iterator[Image]:
        for frame in frames:
            yield frame
            self.done += 1
            self.progress(self.done, self.total)


def _clip_calibration(
    first: Image, calibration_path: Path | None, fov_deg: float, table: str
) -> calib.Calibration:
    if calibration_path is not None:
        return calib.load_calibration(calibration_path)
    return replay_mod.assumed_calibration(first, fov_deg, table)


@dataclass(frozen=True)
class ReplayOptions:
    """How to replay clips: as the ``pooltrace replay`` options."""

    labels: Path
    elevation_deg: float
    model: str
    profile: Path | None = None
    calibration: Path | None = None
    """A calibration file; without one, each clip is calibrated from its first frame."""
    fov_deg: float | None = None
    """The assumed field of view without a calibration (default: the labels')."""


@dataclass(frozen=True)
class MeasureOptions:
    """How to measure a table: as the ``pooltrace measure-table`` options."""

    out: Path
    fov_deg: float
    table: str
    name: str | None = None
    base: Path | None = None
    """The profile to start from (default: the shipped one)."""
    calibration: Path | None = None


def replay_clips(
    clips: Sequence[Path],
    options: ReplayOptions,
    progress: Callable[[int, int], None] = _no_progress,
) -> str:
    """Score labelled clips (``pooltrace replay``) and return the report."""
    labels = replay_mod.load_labels(options.labels)
    counter = _Counter(clips, progress)
    scores = []
    predictor: Predictor | None = None
    physical: list[replay_mod.PhysicalScore] = []
    for clip in clips:
        with Camera(str(clip)) as camera:
            first = camera.read()
            fov = options.fov_deg if options.fov_deg is not None else labels.assumed_fov_deg
            calibration = _clip_calibration(first, options.calibration, fov, labels.table)
            if predictor is None:
                predictor = make_predictor(calibration.table, options.model, options.profile)
            frames = counter.count(itertools.chain([first], camera.frames()))
            records = replay_mod.replay(
                frames,
                calibration,
                camera.fps,
                elevation_deg=options.elevation_deg,
                predictor=predictor,
            )
        scores.append(replay_mod.score_clip(clip.name, records, labels))
        if isinstance(predictor, PhysicalPredictor):
            physical += replay_mod.compare_physics(clip.name, records, labels, predictor.simulator)
        log.info("replayed %s (%d frames)", clip, len(records))
    report = replay_mod.format_report(scores)
    if physical:
        report += "\n" + replay_mod.format_physics(physical)
    return report


def measure_clips(
    clips: Sequence[Path],
    options: MeasureOptions,
    progress: Callable[[int, int], None] = _no_progress,
) -> tuple[str, TableProfile]:
    """Measure a table from clips (``pooltrace measure-table``), write the profile, and
    return the report and the profile."""
    base = default_profile() if options.base is None else load_profile(options.base)
    counter = _Counter(clips, progress)
    histories: dict[str, measure_mod.Histories] = {}
    size = base.table_size
    for clip in clips:
        with Camera(str(clip)) as camera:
            first = camera.read()
            calibration = _clip_calibration(
                first, options.calibration, options.fov_deg, options.table
            )
            problem = size_mismatch(base, calibration.table)
            if problem is not None:
                raise ProfileError(problem)
            size = calibration.table
            log.info("searching every frame of %s for balls (this takes a while)", clip)
            frames = counter.count(itertools.chain([first], camera.frames()))
            histories[clip.name] = measure_mod.detect_clip(frames, calibration, camera.fps)
    log.info("fitting the cushion restitution by replaying each bounce in pooltool")
    measurement = measure_mod.measure(histories, size, base)
    profile = measure_mod.measured_profile(base, measurement, options.name or options.out.stem)
    save_profile(profile, options.out)
    log.info("wrote table profile '%s' to %s", profile.name, options.out)
    return measure_mod.format_measurement(measurement), profile


@dataclass
class Job:
    """A background job and how far it has got."""

    id: str
    kind: str
    state: str = "queued"
    done: int = 0
    total: int = 0
    report: str = ""
    error: str = ""
    result: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "state": self.state,
            "done": self.done,
            "total": self.total,
            "progress": round(self.done / self.total, 4) if self.total else 0.0,
            "report": self.report,
            "error": self.error,
            "result": self.result,
        }


class Jobs:
    """Runs jobs one at a time in a background thread."""

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pooltrace-job")

    def submit(self, kind: str, work: Callable[[Job], str]) -> Job:
        job = Job(uuid.uuid4().hex[:12], kind)
        with self._lock:
            self._jobs[job.id] = job
        self._pool.submit(self._run, job, work)
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def all(self) -> list[Job]:
        with self._lock:
            return list(self._jobs.values())

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _run(job: Job, work: Callable[[Job], str]) -> None:
        job.state = "running"
        try:
            job.report = work(job)
            job.state = "done"
        except Exception as error:  # a failed job reports why
            log.exception("job %s (%s) failed", job.id, job.kind)
            job.error, job.state = str(error), "failed"


def progress_of(job: Job) -> Callable[[int, int], None]:
    def update(done: int, total: int) -> None:
        job.done, job.total = done, total

    return update
