"""Run pooltrace serve for the end-to-end tests on a synthetic table (ADR-0013).

    uv run python web/e2e/serve_fixture.py --port 8765 --token e2e-token

It renders a table clip and its calibration with ``tests/synthetic.py`` into a temporary
data directory (plus camera intrinsics and an empty shot-labels file), then serves it with
the built app from ``web/dist``. No camera is needed.

``--scenario`` stages a start that is missing or misconfigured, for the onboarding tests
(``e2e/onboarding.spec.ts``): ``nocamera`` (a configured install whose webcam cannot be
opened), ``uncalibrated`` (a clip but no calibration and no intrinsics), ``mismatch``
(the table in view is 9 ft, calibrated and profiled as 7 ft) and ``empty`` (nothing at all).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))  # for tests.synthetic and tests.test_balls

from tests.test_balls import scene  # noqa: E402

from pooltrace import calibration as calib  # noqa: E402 - after the path
from pooltrace.cli import main  # noqa: E402
from pooltrace.setup import accept_table, propose_table  # noqa: E402
from pooltrace.table import STANDARD_SIZES  # noqa: E402

FPS = 30.0
FRAMES = 90


SCENARIOS = ("ok", "nocamera", "uncalibrated", "mismatch", "empty")
NO_CAMERA = 99  # a webcam index that does not exist, so opening it fails the same everywhere


def make_data_dir(root: Path, scenario: str = "ok") -> None:
    if scenario == "empty":
        return
    (root / "clips").mkdir()
    # The mismatch scenario films a 9 ft table that is configured as a 7 ft one.
    filmed = STANDARD_SIZES[-1] if scenario == "mismatch" else STANDARD_SIZES[0]
    _, calibration, _, frame = scene(filmed, 1700.0, 400.0)
    height, width = frame.shape[:2]
    writer = cv2.VideoWriter(
        str(root / "clips" / "table.avi"), cv2.VideoWriter.fourcc(*"MJPG"), FPS, (width, height)
    )
    for _ in range(FRAMES):
        writer.write(frame)
    writer.release()
    labels = {"calibration": {"assumed_horizontal_fov_deg": 70.0, "table": "7ft"}, "shots": []}
    (root / "labels.json").write_text(json.dumps(labels))
    if scenario == "uncalibrated":
        return
    # Calibrate as a user would (detect the outline, accept it), so the drift check agrees.
    proposal = propose_table(frame, calibration.intrinsics)
    if proposal.corners_px is None:
        msg = f"no table outline in the synthetic frame: {proposal.reason}"
        raise RuntimeError(msg)
    size = STANDARD_SIZES[0]
    detected = accept_table(
        proposal.corners_px, calibration.intrinsics, size, calib.CornerSource.AUTO
    )
    calib.save_calibration(detected, root / "calibration.json")
    calib.save_intrinsics(calibration.intrinsics, root / "intrinsics.json")


def run() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", default="e2e-token")
    parser.add_argument("--scenario", choices=SCENARIOS, default="ok")
    args = parser.parse_args()
    camera = args.scenario in ("nocamera", "empty")
    with tempfile.TemporaryDirectory(prefix="pooltrace-e2e-") as data:
        make_data_dir(Path(data), args.scenario)
        return main([
            *(["--camera", str(NO_CAMERA)] if camera else []),
            "serve", "--data-dir", data, *([] if camera else ["--video", "clips/table.avi"]),
            "--loop", "--host", "127.0.0.1", "--port", str(args.port), "--token", args.token,
            "--web-dir", str(ROOT / "web" / "dist"),
        ])  # fmt: skip


if __name__ == "__main__":
    sys.exit(run())
