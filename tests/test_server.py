"""``pooltrace serve`` headless: the API, the live state, the video streams and access
control, on synthetic clips (ADR-0011)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from pooltrace import calibration as calib
from pooltrace.cli import main as cli_main
from pooltrace.engine import Engine, Settings, Source
from pooltrace.overlay import camera_projection
from pooltrace.profile import default_profile, save_profile
from pooltrace.server import create_app
from pooltrace.table import BALL_RADIUS_MM, STANDARD_SIZES
from tests.synthetic import render_checkerboard_views, true_intrinsics
from tests.test_balls import scene

if TYPE_CHECKING:
    from collections.abc import Iterator

TOKEN = "test-token"  # noqa: S105 - a test token
AUTH = {"Authorization": f"Bearer {TOKEN}"}
FPS = 30.0
PATTERN = (9, 6)
SQUARE_MM = 25.0
JPEG_START = b"\xff\xd8"
TABLE_FRAMES = 90


def write_clip(path: Path, frames: list[np.ndarray], repeat: int = 1) -> None:
    height, width = frames[0].shape[:2]
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), FPS, (width, height))
    for frame in frames:
        for _ in range(repeat):
            writer.write(frame)
    writer.release()


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A data directory with a table clip, its calibration, a checkerboard clip, a profile
    for another table and shot labels."""
    root = tmp_path_factory.mktemp("serve")
    (root / "clips").mkdir()
    (root / "profiles").mkdir()
    _, calibration, _, frame = scene(STANDARD_SIZES[0], 1700.0, 400.0)
    write_clip(root / "clips" / "table.avi", [frame], repeat=TABLE_FRAMES)
    calib.save_calibration(calibration, root / "calibration.json")
    calib.save_intrinsics(calibration.intrinsics, root / "intrinsics.json")
    boards = render_checkerboard_views(true_intrinsics(), PATTERN, SQUARE_MM, count=8)
    write_clip(root / "clips" / "board.avi", boards, repeat=6)
    nine = default_profile().with_values(name="club 9ft", length_mm=2540.0, width_mm=1270.0)
    save_profile(nine, root / "profiles" / "club-9ft.toml")
    labels = {"calibration": {"assumed_horizontal_fov_deg": 70.0, "table": "7ft"}, "shots": []}
    (root / "labels.json").write_text(json.dumps(labels))
    return root


def running(engine: Engine) -> Iterator[TestClient]:
    engine.start()
    try:
        with TestClient(create_app(engine, TOKEN)) as client:
            yield client
    finally:
        engine.stop()


@pytest.fixture(scope="module")
def client(data_dir: Path) -> Iterator[TestClient]:
    """A server playing the table clip in a loop with its calibration."""
    engine = Engine(data_dir, Source(video="clips/table.avi", loop=True), "calibration.json")
    yield from running(engine)


@pytest.fixture
def board_client(data_dir: Path) -> Iterator[TestClient]:
    """A server playing the checkerboard clip, not yet calibrated."""
    engine = Engine(data_dir, Source(video="clips/board.avi", loop=True), None,
                    Settings(model="geometric"))  # fmt: skip
    yield from running(engine)


def states(client: TestClient, count: int) -> list[dict[str, Any]]:
    with client.websocket_connect(f"/ws/state?token={TOKEN}&frames={count}") as socket:
        return [socket.receive_json() for _ in range(count)]


def jpegs(body: bytes) -> list[np.ndarray]:
    images: list[np.ndarray] = []
    for part in body.split(b"--frame")[1:]:
        jpeg = part[part.index(JPEG_START) :].rstrip(b"\r\n")
        image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        assert image is not None
        images.append(np.asarray(image))
    return images


def wait_until(check: Any, timeout: float = 20.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.1)
    pytest.fail("timed out")


# Access.


def test_every_route_refuses_a_request_without_the_token(client: TestClient) -> None:
    schema = client.get("/openapi.json", headers=AUTH).json()
    requests = [("get", "/"), ("get", "/openapi.json"), ("get", "/docs")]
    requests += [(method, path) for path, item in schema["paths"].items() for method in item]

    for method, path in requests:
        concrete = path.replace("{job_id}", "x")
        assert client.request(method, concrete).status_code == 401, (method, path)
        assert client.request(method, concrete + "?token=wrong").status_code == 401
        assert (
            client.request(method, concrete, headers={"Authorization": "Bearer wrong"}).status_code
            == 401
        )
    assert len(requests) > 25


def test_the_websocket_and_video_streams_refuse_a_missing_token(client: TestClient) -> None:
    for url in ("/ws/state", "/ws/state?token=wrong"):
        with pytest.raises(WebSocketDisconnect) as refused, client.websocket_connect(url):
            pass
        assert refused.value.code == 1008
    for stream in ("/stream/raw.mjpg?frames=1", "/stream/overlay.mjpg?frames=1"):
        assert client.get(stream).status_code == 401
        assert client.get(stream + f"&token={TOKEN}").status_code == 200


def test_the_token_works_as_a_header_or_in_the_query(client: TestClient) -> None:
    assert client.get("/api/status", headers=AUTH).status_code == 200
    assert client.get(f"/api/status?token={TOKEN}").status_code == 200


def test_the_docs_pages_pass_the_token_on_to_the_schema(client: TestClient) -> None:
    # The stock pages fetch /openapi.json without the token and failed with 401.
    for page in ("/docs", "/redoc"):
        html = client.get(f"{page}?token={TOKEN}").text
        assert f"/openapi.json?token={TOKEN}" in html, page
    assert client.get(f"/openapi.json?token={TOKEN}").status_code == 200


def test_the_default_relative_data_directory_lists_its_files(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `pooltrace serve` defaults to --data-dir ".", where glob yields relative paths; naming
    # them to clients used to fail with "'calibration.json' is not in the subpath of ...".
    monkeypatch.chdir(data_dir)
    engine = Engine(Path(), Source(video="clips/table.avi", loop=True), "calibration.json")
    for client in running(engine):
        calibrations = client.get("/api/calibrations", headers=AUTH)
        assert calibrations.status_code == 200
        assert "calibration.json" in {c["file"] for c in calibrations.json()}
        assert client.get("/api/clips", headers=AUTH).status_code == 200
        assert client.get("/api/profiles", headers=AUTH).status_code == 200


def test_a_camera_that_cannot_be_opened_leaves_the_engine_ready_for_another_source(
    data_dir: Path,
) -> None:
    # Webcam 99 does not exist. The failure used to end the engine's thread, so choosing a clip
    # afterwards ran inline, reported "running" and never produced a frame.
    engine = Engine(data_dir, Source(camera=99), "calibration.json")
    for client in running(engine):
        deadline = time.monotonic() + 10.0
        while client.get("/api/status", headers=AUTH).json()["state"] != "failed":
            assert time.monotonic() < deadline, "the engine did not report the failed camera"
            time.sleep(0.05)
        status = client.get("/api/status", headers=AUTH).json()
        assert "could not open camera 99" in status["error"]
        refused = client.put("/api/source", headers=AUTH, json={"camera": 98})
        assert refused.status_code == 400
        assert "could not open camera 98" in refused.json()["detail"]
        chosen = client.put("/api/source", headers=AUTH, json={"video": "clips/table.avi"})
        assert chosen.status_code == 200
        assert states(client, 1)[0]["frame"] >= 0
        recovered = client.get("/api/status", headers=AUTH).json()
        assert recovered["state"] == "running"
        assert recovered["error"] == ""


# REST.


def test_the_schema_lists_the_api(client: TestClient) -> None:
    paths = client.get("/openapi.json", headers=AUTH).json()["paths"]

    for expected in ("/api/status", "/api/settings", "/api/source", "/api/aim", "/api/recording",
                     "/api/clips", "/api/profiles", "/api/calibrations", "/api/calibration",
                     "/api/calibration/projection", "/api/setup/camera", "/api/setup/camera/grab",
                     "/api/setup/camera/finish", "/api/setup/table/detect",
                     "/api/setup/table/accept", "/api/jobs/replay", "/api/jobs/measure-table",
                     "/api/jobs/{job_id}", "/stream/raw.mjpg", "/stream/overlay.mjpg"):  # fmt: skip
        assert expected in paths


def test_status_reports_the_source_calibration_and_timing(client: TestClient) -> None:
    states(client, 3)
    status = client.get("/api/status", headers=AUTH).json()

    assert status["state"] == "running"
    assert status["source"] == {"camera": None, "video": "clips/table.avi", "loop": True}
    assert status["calibrated"]
    assert status["table"] == "7ft"
    assert status["image_size"] == [1920, 1080]
    assert status["timing"]["frames"] >= 3
    assert status["timing"]["frame_ms_median"] > 0
    assert status["timing"]["latency_ms_median"] >= status["timing"]["frame_ms_median"]


def test_settings_change_the_shot_and_bad_ones_are_refused(client: TestClient) -> None:
    shot = {"speed_mm_s": 2500.0, "follow": 0.3, "side": -0.2}
    changed = client.put("/api/settings", headers=AUTH, json=shot).json()

    assert (changed["speed_mm_s"], changed["follow"], changed["side"]) == (2500.0, 0.3, -0.2)
    assert (
        client.get("/api/status", headers=AUTH).json()["shot_settings"]
        == "2.50 m/s, follow 0.3, left 0.2"
    )
    assert client.put("/api/settings", headers=AUTH, json={"speed_mm_s": 99999}).status_code == 400
    assert client.put("/api/settings", headers=AUTH, json={"model": "magic"}).status_code == 400
    refused = client.put("/api/settings", headers=AUTH, json={"profile": "profiles/club-9ft.toml"})
    assert refused.status_code == 400
    assert "2540 x 1270 mm" in refused.json()["detail"]
    assert client.get("/api/settings", headers=AUTH).json()["profile"] is None
    client.put(
        "/api/settings", headers=AUTH, json={"speed_mm_s": 1500.0, "follow": 0.0, "side": 0.0}
    )


def test_an_aim_through_the_api_gives_a_prediction(client: TestClient) -> None:
    balls = wait_until(lambda: next((s["balls"] for s in states(client, 3)
                                     if any(b["cue"] for b in s["balls"])), None))  # fmt: skip
    cue = next(ball for ball in balls if ball["cue"])
    other = next(ball for ball in balls if not ball["cue"])

    assert (
        client.put("/api/aim", headers=AUTH, json={"point_mm": other["position_mm"]}).status_code
        == 200
    )
    aimed = wait_until(lambda: next((s for s in states(client, 5) if s["prediction"]), None))
    client.delete("/api/aim", headers=AUTH)
    cleared = wait_until(
        lambda: next((s for s in states(client, 3) if s["aim_point_mm"] is None), None)
    )

    assert aimed["aim_point_mm"] == pytest.approx(other["position_mm"], abs=0.1)
    assert aimed["prediction"]["paths"][0]["cue"]
    assert aimed["prediction"]["paths"][0]["points_mm"][0] == pytest.approx(
        cue["position_mm"], abs=5.0
    )
    assert "mouse aim" in aimed["summary"]
    assert cleared["prediction"] is None


def test_files_in_the_data_directory_are_listed(client: TestClient) -> None:
    clips = {clip["path"]: clip for clip in client.get("/api/clips", headers=AUTH).json()}
    profiles = client.get("/api/profiles", headers=AUTH).json()
    calibrations = {c["file"]: c for c in client.get("/api/calibrations", headers=AUTH).json()}

    assert clips["clips/table.avi"]["frames"] == TABLE_FRAMES
    assert [p["file"] for p in profiles] == [None, "profiles/club-9ft.toml"]
    assert profiles[0]["rolling_resistance"] == 0.0087
    assert calibrations["calibration.json"]["kind"] == "table"
    assert calibrations["calibration.json"]["in_use"]
    assert calibrations["intrinsics.json"]["kind"] == "camera"


def test_paths_outside_the_data_directory_are_refused(client: TestClient) -> None:
    for body in ({"name": "../escape.mp4"}, {"name": "/tmp/escape.mp4"}):  # noqa: S108 - must be refused
        assert client.post("/api/recording", headers=AUTH, json=body).status_code == 400
    assert client.put("/api/source", headers=AUTH, json={"video": "../x.avi"}).status_code == 400
    assert (
        client.put("/api/calibration", headers=AUTH, json={"file": "../c.json"}).status_code == 400
    )


def test_a_recording_writes_the_raw_frames_to_a_clip(client: TestClient, data_dir: Path) -> None:
    started = client.post("/api/recording", headers=AUTH, json={"name": "clips/rec.avi"}).json()
    states(client, 10)
    stopped = client.delete("/api/recording", headers=AUTH).json()

    assert started["path"] == "clips/rec.avi"
    assert stopped["seconds"] > 0
    capture = cv2.VideoCapture(str(data_dir / "clips" / "rec.avi"))
    ok, frame = capture.read()
    capture.release()
    assert ok
    assert frame.shape == (1080, 1920, 3)
    assert client.delete("/api/recording", headers=AUTH).status_code == 400


def test_the_projection_maps_table_mm_to_the_calibrated_image(
    client: TestClient, data_dir: Path
) -> None:
    projection = client.get("/api/calibration/projection", headers=AUTH).json()
    calibration = calib.load_calibration(data_dir / "calibration.json")
    points = np.array([[0.0, 0.0], [1980.0, 990.0], [600.0, 300.0]])

    homography = np.array(projection["homography"])
    mapped = (homography @ np.column_stack([points, np.ones(3)]).T).T
    expected = camera_projection(calibration)(points, BALL_RADIUS_MM)

    assert projection["image_size"] == [1920, 1080]
    np.testing.assert_allclose(mapped[:, :2] / mapped[:, 2:], expected, atol=0.5)


# Streams and page.


def test_live_state_messages_are_numbered_and_in_table_mm(client: TestClient) -> None:
    wait_until(lambda: any(b["cue"] for b in states(client, 1)[0]["balls"]))
    messages = states(client, 5)

    frames = [message["frame"] for message in messages]
    assert frames == sorted(set(frames))
    for message in messages:
        assert message["calibrated"]
        assert message["phase"] in ("idle", "aiming", "shot")
        assert message["published"] >= message["captured"]
        assert len(message["balls"]) >= 10
        for ball in message["balls"]:
            x, y = ball["position_mm"]
            assert 0 < x < 1980
            assert 0 < y < 990
    assert sum(ball["cue"] for ball in messages[-1]["balls"]) == 1


def test_the_video_streams_send_jpeg_frames(client: TestClient) -> None:
    raw = client.get(f"/stream/raw.mjpg?token={TOKEN}&frames=2")
    overlay = client.get(f"/stream/overlay.mjpg?token={TOKEN}&frames=2&width=960")

    assert raw.headers["content-type"] == "multipart/x-mixed-replace; boundary=frame"
    raw_frames, overlay_frames = jpegs(raw.content), jpegs(overlay.content)
    assert len(raw_frames) == 2
    assert len(overlay_frames) == 2
    assert raw_frames[0].shape == (1080, 1920, 3)
    assert overlay_frames[0].shape == (540, 960, 3)
    small_raw = cv2.resize(raw_frames[0], (960, 540), interpolation=cv2.INTER_AREA)
    assert float(np.mean(cv2.absdiff(small_raw, overlay_frames[0]))) > 0.5  # rings drawn


def test_the_test_page_is_served(client: TestClient) -> None:
    page = client.get(f"/?token={TOKEN}")

    assert page.status_code == 200
    assert "/ws/state" in page.text
    assert "/stream/raw.mjpg" in page.text
    assert "/api/calibration/projection" in page.text


# Calibration and jobs.


def test_the_camera_is_calibrated_step_by_step(board_client: TestClient, data_dir: Path) -> None:
    assert board_client.post("/api/setup/camera/grab", headers=AUTH).status_code == 409
    board_client.post(
        "/api/setup/camera", headers=AUTH, json={"pattern": "9x6", "square_mm": SQUARE_MM}
    )
    states(board_client, 1)
    assert (
        board_client.post("/api/setup/camera/finish", headers=AUTH).status_code == 400
    )  # no views
    views = 0
    deadline = time.monotonic() + 30.0
    while views < 6 and time.monotonic() < deadline:
        grabbed = board_client.post("/api/setup/camera/grab", headers=AUTH).json()
        views = grabbed["views"]
        time.sleep(0.25)  # a new view every 0.2 s

    finished = board_client.post(
        "/api/setup/camera/finish", headers=AUTH, json={"out": "cam.json"}
    ).json()

    assert finished["file"] == "cam.json"
    assert finished["fx"] == pytest.approx(true_intrinsics().fx, rel=0.03)
    assert calib.load_intrinsics(data_dir / "cam.json").image_size == true_intrinsics().image_size


def test_the_table_is_calibrated_step_by_step(client: TestClient, data_dir: Path) -> None:
    proposal = client.post("/api/setup/table/detect", headers=AUTH, json={}).json()
    accepted = client.post("/api/setup/table/accept", headers=AUTH,
                           json={"size": "7ft", "out": "new-calibration.json"}).json()  # fmt: skip

    assert proposal["confident"]
    assert len(proposal["corners_px"]) == 4
    assert accepted["file"] == "new-calibration.json"
    assert accepted["table"]["name"] == "7ft"
    assert (data_dir / "new-calibration.json").exists()
    assert wait_until(lambda: states(client, 1)[0]["calibrated"])
    assert (
        client.put("/api/calibration", headers=AUTH, json={"file": "calibration.json"}).json()[
            "file"
        ]
        == "calibration.json"
    )


def test_measure_table_and_replay_run_as_jobs_with_progress(
    client: TestClient, data_dir: Path
) -> None:
    measure_request = {"clips": ["clips/table.avi"], "out": "profiles/measured.toml",
                       "calibration": "calibration.json"}  # fmt: skip
    replay_request = {"clips": ["clips/table.avi"], "labels": "labels.json",
                      "calibration": "calibration.json", "model": "geometric"}  # fmt: skip
    measure = client.post("/api/jobs/measure-table", headers=AUTH, json=measure_request).json()
    replay = client.post("/api/jobs/replay", headers=AUTH, json=replay_request).json()

    def finished(job_id: str) -> dict[str, Any] | None:
        job: dict[str, Any] = client.get(f"/api/jobs/{job_id}", headers=AUTH).json()
        return job if job["state"] in ("done", "failed") else None

    done = {
        job["id"]: wait_until(lambda j=job: finished(j["id"]), 120.0) for job in (measure, replay)
    }
    measured, replayed = done[measure["id"]], done[replay["id"]]
    assert measured["state"] == "done", measured["error"]
    assert (measured["done"], measured["total"], measured["progress"]) == (
        TABLE_FRAMES,
        TABLE_FRAMES,
        1.0,
    )
    assert measured["result"]["profile"] == "profiles/measured.toml"
    assert "rolling resistance" in measured["report"]
    assert (data_dir / "profiles" / "measured.toml").exists()
    assert replayed["state"] == "done", replayed["error"]
    assert replayed["progress"] == 1.0
    assert "median" in replayed["report"]
    assert client.get("/api/jobs/nope", headers=AUTH).status_code == 404


def test_a_linked_folder_in_the_data_directory_is_used(tmp_path: Path, data_dir: Path) -> None:
    root = tmp_path / "data"
    root.mkdir()
    (root / "clips").symlink_to(data_dir / "clips")
    engine = Engine(root, Source(video="clips/table.avi"), None, Settings(model="geometric"))
    engine.data_dir = Path(os.path.relpath(root))  # as given on the command line

    for client in running(engine):
        listed = [clip["path"] for clip in client.get("/api/clips", headers=AUTH).json()]
        assert "clips/table.avi" in listed
        assert states(client, 1)[0]["frame"] >= 0


# Every setting and the source, through the API.


def test_every_setting_can_be_changed_and_bad_values_are_refused(
    client: TestClient, data_dir: Path
) -> None:
    seven = default_profile().with_values(name="home 7ft", rolling_resistance=0.011)
    save_profile(seven, data_dir / "profiles" / "home-7ft.toml")

    elevation = client.put("/api/settings", headers=AUTH, json={"cue_elevation_deg": 15.0})
    geometric = client.put("/api/settings", headers=AUTH, json={"model": "geometric"})
    status = client.get("/api/status", headers=AUTH).json()
    home = {"model": "physical", "profile": "profiles/home-7ft.toml"}
    physical = client.put("/api/settings", headers=AUTH, json=home)
    default = client.put(
        "/api/settings", headers=AUTH, json={"profile": "", "cue_elevation_deg": 10.0}
    )

    assert elevation.json()["cue_elevation_deg"] == 15.0
    assert geometric.json()["model"] == "geometric"
    assert status["shot_settings"]
    assert physical.json()["profile"] == "profiles/home-7ft.toml"
    assert physical.json()["model"] == "physical"
    assert default.json()["profile"] is None
    for bad in ({"cue_elevation_deg": 60.0}, {"cue_elevation_deg": -1.0}, {"follow": 0.9},
                {"profile": "profiles/missing.toml"}):  # fmt: skip
        assert client.put("/api/settings", headers=AUTH, json=bad).status_code in (400, 404), bad
    assert wait_until(lambda: states(client, 1)[0]["calibrated"])


def test_the_source_switches_to_another_clip(board_client: TestClient) -> None:
    switched = board_client.put("/api/source", headers=AUTH,
                                json={"video": "clips/table.avi", "loop": True})  # fmt: skip
    frame = wait_until(lambda: next((s for s in states(board_client, 2)), None))
    status = board_client.get("/api/status", headers=AUTH).json()

    assert switched.json() == {"camera": None, "video": "clips/table.avi", "loop": True}
    assert status["source"]["video"] == "clips/table.avi"
    assert status["image_size"] == [1920, 1080]
    assert frame["frame"] >= 0
    assert board_client.put("/api/source", headers=AUTH, json={}).status_code == 400
    assert (
        board_client.put("/api/source", headers=AUTH, json={"video": "clips/none.avi"}).status_code
        == 404
    )


class FakeWebcam:
    """Stands in for ``capture.Camera`` on a webcam index: endless copies of one frame."""

    opened: ClassVar[list[int | str]] = []

    def __init__(
        self, source: int | str = 0, width: int | None = None, height: int | None = None
    ) -> None:
        del width, height
        self.opened.append(source)
        self.frame = np.full((480, 640, 3), 90, np.uint8)

    @property
    def fps(self) -> float:
        return FPS

    def read(self) -> np.ndarray:
        return self.frame

    def frames(self) -> Iterator[np.ndarray]:
        while True:
            time.sleep(1 / FPS)  # like a webcam, which delivers frames at its own rate
            yield self.frame

    def close(self) -> None:
        pass


def test_the_webcam_is_the_source_by_default(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("pooltrace.engine.Camera", FakeWebcam)
    FakeWebcam.opened = []
    engine = Engine(data_dir, Source(camera=2), None, Settings(model="geometric"))

    for client in running(engine):
        messages = states(client, 3)
        status = client.get("/api/status", headers=AUTH).json()
        raw = jpegs(client.get(f"/stream/raw.mjpg?token={TOKEN}&frames=1").content)
        assert status["source"] == {"camera": 2, "video": None, "loop": False}
        assert status["state"] == "running"
        assert not status["calibrated"]
        assert [m["frame"] for m in messages] == sorted({m["frame"] for m in messages})
        assert raw[0].shape == (480, 640, 3)
    assert FakeWebcam.opened == [2]


def test_pooltrace_serve_prints_the_token_and_addresses_and_serves_the_app(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    served: dict[str, Any] = {}

    def fake_run(app: Any, host: str, port: int, log_level: str) -> None:
        del log_level
        served.update(host=host, port=port)
        with TestClient(app) as client:
            served["refused"] = client.get("/api/status").status_code
            served["status"] = client.get("/api/status?token=fixed-token").json()

    monkeypatch.setattr("pooltrace.engine.Camera", FakeWebcam)
    monkeypatch.setattr("pooltrace.cli.uvicorn.run", fake_run)
    monkeypatch.chdir(data_dir)
    FakeWebcam.opened = []

    code = cli_main(["--camera", "1", "serve", "--token", "fixed-token", "--port", "8123",
                     "--model", "geometric", "--calibration", "none.json"])  # fmt: skip
    printed = capsys.readouterr().out

    assert code == 0
    assert served["host"] == "0.0.0.0"  # noqa: S104 - the local network, by design
    assert served["port"] == 8123
    assert served["refused"] == 401
    assert served["status"]["source"]["camera"] == 1
    assert "access token: fixed-token" in printed
    assert "http://127.0.0.1:8123/?token=fixed-token" in printed
    assert FakeWebcam.opened == [1]


# API additions (ADR-0013).


def test_the_webcams_that_open_are_listed_and_the_one_in_use_is_not_opened(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    probed: list[int] = []

    def probe(index: int) -> tuple[int, int] | None:
        probed.append(index)
        return (1920, 1080) if index in (0, 4) else None

    monkeypatch.setattr("pooltrace.engine.Camera", FakeWebcam)
    monkeypatch.setattr("pooltrace.engine.probe_camera", probe)
    engine = Engine(data_dir, Source(camera=2), None, Settings(model="geometric"))

    for client in running(engine):
        listed = client.get("/api/cameras", headers=AUTH).json()
        assert listed == [
            {"index": 0, "in_use": False, "size": [1920, 1080]},
            {"index": 2, "in_use": True, "size": None},
            {"index": 4, "in_use": False, "size": [1920, 1080]},
        ]
    assert 2 not in probed
    assert sorted(probed) == [0, 1, 3, 4, 5, 6, 7, 8, 9]


def test_label_files_are_listed(client: TestClient) -> None:
    listed = client.get("/api/labels", headers=AUTH).json()

    assert listed == [{"file": "labels.json", "shots": 0, "table": "7ft", "fov_deg": 70.0}]


def test_one_still_frame_is_a_jpeg(client: TestClient) -> None:
    states(client, 1)
    full = client.get("/api/frame.jpg", headers=AUTH)
    small = client.get("/api/frame.jpg?width=480", headers=AUTH)

    assert full.headers["content-type"] == "image/jpeg"
    decoded = cv2.imdecode(np.frombuffer(full.content, np.uint8), cv2.IMREAD_COLOR)
    smaller = cv2.imdecode(np.frombuffer(small.content, np.uint8), cv2.IMREAD_COLOR)
    assert decoded is not None
    assert smaller is not None
    assert decoded.shape == (1080, 1920, 3)
    assert smaller.shape == (270, 480, 3)
    assert client.get("/api/frame.jpg").status_code == 401


def test_every_state_message_carries_the_settings_and_their_version(client: TestClient) -> None:
    before = states(client, 1)[0]
    client.put("/api/settings", headers=AUTH, json={"speed_mm_s": 2000.0})
    after = wait_until(
        lambda: next((s for s in states(client, 2) if s["settings"]["speed_mm_s"] == 2000.0), None)
    )
    client.put("/api/settings", headers=AUTH, json={"speed_mm_s": 1500.0})

    assert before["settings"]["model"] == "physical"
    assert "m/s" in before["settings"]["shot"]
    assert after["settings_version"] > before["settings_version"]


# Serving the built app (ADR-0013).


@pytest.fixture
def built_app(tmp_path: Path) -> Path:
    app = tmp_path / "dist"
    (app / "assets").mkdir(parents=True)
    (app / "index.html").write_text("<!doctype html><title>pooltrace app</title>")
    (app / "assets" / "app.js").write_text("console.log('app')")
    (app / "openapi.json").write_text("{}")  # must never shadow the API's schema
    return app


def test_the_built_app_is_served_without_the_token_but_the_api_is_not(
    data_dir: Path, built_app: Path
) -> None:
    engine = Engine(data_dir, Source(video="clips/table.avi", loop=True), "calibration.json")
    engine.start()
    try:
        with TestClient(create_app(engine, TOKEN, web_dir=built_app)) as client:
            assert "pooltrace app" in client.get("/").text
            assert client.get("/assets/app.js").text == "console.log('app')"
            assert client.get("/assets/missing.js").status_code == 401
            assert client.get("/../calibration.json").status_code in (401, 404)
            schema = client.get("/openapi.json", headers=AUTH).json()
            for path, item in schema["paths"].items():
                for method in item:
                    concrete = path.replace("{job_id}", "x")
                    assert client.request(method, concrete).status_code == 401, (method, path)
            assert client.get("/openapi.json").status_code == 401
            assert client.get("/docs").status_code == 401
            assert client.get("/stream/raw.mjpg?frames=1").status_code == 401
            with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws/state"):
                pass
            assert client.get("/api/status", headers=AUTH).status_code == 200
            assert "paths" in client.get("/openapi.json", headers=AUTH).json()
    finally:
        engine.stop()


def test_without_a_build_the_test_page_needs_the_token_and_says_how_to_build(
    client: TestClient,
) -> None:
    assert client.get("/").status_code == 401
    page = client.get(f"/?token={TOKEN}").text

    assert "/ws/state" in page
    assert "pnpm build" in page
