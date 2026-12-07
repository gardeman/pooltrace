"""``pooltrace serve``: the REST API, the live-state WebSocket, the MJPEG streams and a
test page, around an :class:`~pooltrace.engine.Engine` (ADR-0011).

Every HTTP request and WebSocket connection must carry the access token, as
``Authorization: Bearer <token>`` or ``?token=<token>`` (browsers cannot add headers to
``<img>`` or WebSocket requests). Positions are in table millimetres throughout;
``/api/calibration/projection`` maps them into the camera image.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import urlencode

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from pooltrace import calibration as calib
from pooltrace import jobs as jobs_mod
from pooltrace.engine import Engine, EngineError, Source, data_name, data_path, list_cameras
from pooltrace.live import add_shot_overlay, render_live_views
from pooltrace.overlay import camera_projection
from pooltrace.profile import ProfileError, default_profile, load_profile
from pooltrace.setup import CameraSession, SetupError, TableProposal, accept_table, propose_table
from pooltrace.state import Snapshot, state_message
from pooltrace.table import BALL_RADIUS_MM, size_by_name

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable

    from starlette.requests import Request
    from starlette.types import ASGIApp, Receive, Scope, Send

API_VERSION = "1"
JPEG_QUALITY = 80
BOUNDARY = "frame"
STREAM_WAIT_S = 1.0
FINISHED = ("ended", "failed", "idle")
CLIP_SUFFIXES = (".mp4", ".avi", ".mov", ".mkv")
PROJECTION_GRID = 9
"""Table points per side used to fit the projection homography."""
WEBSOCKET_POLICY_VIOLATION = 1008
PROTECTED_PREFIXES = ("/api", "/ws", "/stream", "/docs", "/redoc", "/openapi.json")
"""Paths that always need the token, even when a file of the same name were in the app."""
BUILD_HINT = (
    '<p class="muted">This is the test page. Build the web app for the full interface: '
    "<code>cd web &amp;&amp; pnpm install &amp;&amp; pnpm build</code>, then restart "
    "<code>pooltrace serve</code>.</p>"
)

WidthQuery = Annotated[int | None, Query(gt=0, description="scale frames to this width")]
FpsQuery = Annotated[
    float | None, Query(gt=0, description="send at most this many frames a second")
]
FramesQuery = Annotated[int | None, Query(gt=0, description="stop after this many frames")]


def new_token() -> str:
    return secrets.token_urlsafe(16)


class TokenGuard:
    """ASGI middleware: refuse every HTTP request and WebSocket without the token, except
    the built app's static files, which hold no data (ADR-0013)."""

    def __init__(
        self, app: ASGIApp, token: str, public: Callable[[str], bool] | None = None
    ) -> None:
        self.app = app
        self.token = token
        self.public = public or (lambda _: False)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or self._allowed(scope):
            await self.app(scope, receive, send)
            return
        if (
            scope["type"] == "http"
            and scope.get("method") in ("GET", "HEAD")
            and self.public(scope["path"])
        ):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": WEBSOCKET_POLICY_VIOLATION})
            return
        body = json.dumps({"detail": "missing or wrong access token"}).encode()
        headers = [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]
        await send({"type": "http.response.start", "status": 401, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    def _allowed(self, scope: Scope) -> bool:
        offered = []
        for name, value in scope.get("headers", []):
            if name == b"authorization" and value.lower().startswith(b"bearer "):
                offered.append(value[7:].decode(errors="replace").strip())
        for part in scope.get("query_string", b"").decode(errors="replace").split("&"):
            key, _, value = part.partition("=")
            if key == "token":
                offered.append(value)
        return any(secrets.compare_digest(given, self.token) for given in offered)


# Request bodies.


class SettingsChange(BaseModel):
    model: str | None = None
    profile: str | None = Field(
        None, description="profile in the data directory, '' for the default"
    )
    cue_elevation_deg: float | None = None
    speed_mm_s: float | None = None
    follow: float | None = None
    side: float | None = None


class SourceChange(BaseModel):
    camera: int | None = Field(None, description="webcam index")
    video: str | None = Field(None, description="clip in the data directory")
    loop: bool = False


class AimPoint(BaseModel):
    point_mm: tuple[float, float]


class RecordingStart(BaseModel):
    name: str | None = Field(None, description="clip to write, default clips/rec-<time>.mp4")


class CalibrationChoice(BaseModel):
    file: str


class CameraSetup(BaseModel):
    pattern: str = Field("9x6", description="inner corners, columns x rows")
    square_mm: float = 25.0


class CameraFinish(BaseModel):
    out: str = "intrinsics.json"


class TableDetect(BaseModel):
    intrinsics: str = "intrinsics.json"


class TableAccept(BaseModel):
    size: str | None = Field(None, description="7ft, 8ft or 9ft; default: the estimate")
    corners_px: list[tuple[float, float]] | None = Field(
        None, description="four picked corners; default: the detected ones"
    )
    intrinsics: str = "intrinsics.json"
    out: str = "calibration.json"


class ReplayJob(BaseModel):
    clips: list[str]
    labels: str
    calibration: str | None = None
    fov: float | None = None
    model: str | None = None
    profile: str | None = None
    cue_elevation_deg: float | None = None


class MeasureJob(BaseModel):
    clips: list[str]
    out: str
    name: str | None = None
    profile: str | None = None
    calibration: str | None = None
    fov: float = 70.0
    table: str = "7ft"


class _Setup:
    """Calibration sessions in progress."""

    def __init__(self) -> None:
        self.camera: CameraSession | None = None
        self.proposal: TableProposal | None = None


def create_app(  # noqa: C901, PLR0915 - one route per function
    engine: Engine, token: str, jobs: jobs_mod.Jobs | None = None, web_dir: Path | None = None
) -> FastAPI:
    """The pooltrace API around a started ``engine``, guarded by ``token``, serving the
    built web app from ``web_dir`` when it holds one (ADR-0013)."""
    app_dir = web_dir if web_dir is not None and (web_dir / "index.html").is_file() else None
    job_runner = jobs or jobs_mod.Jobs()
    setup = _Setup()
    data_dir = engine.data_dir

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        job_runner.shutdown()

    app = FastAPI(
        title="pooltrace",
        version=API_VERSION,
        summary="Live shot prediction for pool: control, live state and video (ADR-0011).",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.add_middleware(TokenGuard, token=token, public=_public_files(app_dir))

    # The stock docs pages fetch /openapi.json without the access token, so the token guard
    # answered 401 ("Failed to load API definition"). These pages are only reached with the
    # token, and hand it on to the schema request.
    schema_url = f"/openapi.json?{urlencode({'token': token})}"

    @app.get("/docs", include_in_schema=False)
    async def swagger_docs() -> HTMLResponse:
        return get_swagger_ui_html(openapi_url=schema_url, title=f"{app.title} - API")

    @app.get("/redoc", include_in_schema=False)
    async def redoc_docs() -> HTMLResponse:
        return get_redoc_html(openapi_url=schema_url, title=f"{app.title} - API")

    @app.exception_handler(EngineError)
    @app.exception_handler(SetupError)
    @app.exception_handler(ProfileError)
    @app.exception_handler(calib.CalibrationFileError)
    async def bad_request(_: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=400)

    def path(name: str, *, exists: bool = True) -> Path:
        resolved = data_path(data_dir, name)
        if exists and not resolved.exists():
            raise HTTPException(404, f"{name} not found in the data directory")
        return resolved

    # Page and status.

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def page() -> str:
        if app_dir is not None:
            return (app_dir / "index.html").read_text()
        test_page = resources.files("pooltrace").joinpath("static/index.html").read_text()
        return test_page.replace("<!-- build-hint -->", BUILD_HINT)

    @app.get("/api/status", tags=["status"])
    def status() -> dict[str, Any]:
        """Source, calibration, settings, recording and timing of the live pipeline."""
        return engine.status()

    @app.get("/api/cameras", tags=["settings"])
    def cameras() -> list[dict[str, Any]]:
        """Webcams that open (indexes 0-9); the one in use is not opened again."""
        in_use = engine.source.camera if engine.source.video is None else None
        return list_cameras(in_use)

    @app.get("/api/frame.jpg", tags=["video"], response_class=Response)
    def frame(width: WidthQuery = None) -> Response:
        """The latest camera frame as one JPEG."""
        latest = engine.latest()
        if latest is None:
            raise HTTPException(503, "no frame yet")
        return Response(encode_jpeg(latest.image, width), media_type="image/jpeg")

    @app.get("/api/settings", tags=["settings"])
    def get_settings() -> dict[str, Any]:
        return asdict(engine.settings)

    @app.put("/api/settings", tags=["settings"])
    def put_settings(change: SettingsChange) -> dict[str, Any]:
        """Change the model, table profile, cue elevation, shot speed or spin."""
        changes = change.model_dump(exclude_none=True)
        if changes.get("profile") == "":
            changes["profile"] = None
        if changes.get("profile"):
            path(changes["profile"])
        engine.call(lambda: engine.set_settings(**changes))
        return get_settings()

    @app.put("/api/source", tags=["settings"])
    def put_source(change: SourceChange) -> dict[str, Any]:
        """Read from a webcam or play a clip from the data directory."""
        if (change.camera is None) == (change.video is None):
            raise HTTPException(400, "give either camera or video")
        if change.video is not None:
            path(change.video)
        source = Source(change.camera, change.video, change.loop)
        engine.call(lambda: engine.set_source(source))
        return asdict(engine.source)

    @app.put("/api/aim", tags=["aim"])
    def put_aim(aim: AimPoint) -> dict[str, Any]:
        """Aim the cue ball through this table point (the mouse aim of ``pooltrace run``)."""
        point = np.array(aim.point_mm, dtype=np.float64)
        engine.call(lambda: engine.set_aim(point))
        return {"point_mm": list(aim.point_mm)}

    @app.delete("/api/aim", tags=["aim"])
    def delete_aim() -> dict[str, Any]:
        engine.call(lambda: engine.set_aim(None))
        return {"point_mm": None}

    # Recording.

    @app.get("/api/recording", tags=["recording"])
    def get_recording() -> dict[str, Any] | None:
        return engine.recording_status()

    @app.post("/api/recording", tags=["recording"])
    def start_recording(start: RecordingStart | None = None) -> dict[str, Any]:
        """Record the raw camera frames to a clip in the data directory."""
        name = (start.name if start else None) or f"clips/rec-{_timestamp()}.mp4"
        return engine.call(lambda: engine.start_recording(name))

    @app.delete("/api/recording", tags=["recording"])
    def stop_recording() -> dict[str, Any]:
        return engine.call(engine.stop_recording)

    # Files.

    @app.get("/api/clips", tags=["files"])
    def clips() -> list[dict[str, Any]]:
        """Clips in the data directory."""
        found = sorted(p for p in _walk(data_dir) if p.suffix.lower() in CLIP_SUFFIXES)
        return [
            {
                "path": data_name(data_dir, p),
                "bytes": p.stat().st_size,
                "frames": jobs_mod.frame_count(p),
            }
            for p in found
        ]

    @app.get("/api/profiles", tags=["files"])
    def profiles() -> list[dict[str, Any]]:
        """The shipped default and the table profiles in the data directory."""
        listed = [_profile_entry(None, default_profile())]
        for found in sorted(p for p in _walk(data_dir) if p.suffix == ".toml"):
            try:
                listed.append(_profile_entry(data_name(data_dir, found), load_profile(found)))
            except (ProfileError, OSError):
                continue
        return listed

    @app.get("/api/labels", tags=["files"])
    def labels() -> list[dict[str, Any]]:
        """Shot-label files for replay in the data directory (JSON with shots and calibration)."""
        listed = []
        for found in sorted(p for p in _walk(data_dir) if p.suffix == ".json"):
            try:
                data = json.loads(found.read_text())
            except (OSError, ValueError):
                continue
            if (
                isinstance(data, dict)
                and isinstance(data.get("shots"), list)
                and isinstance(data.get("calibration"), dict)
            ):
                calibration = data["calibration"]
                listed.append(
                    {
                        "file": data_name(data_dir, found),
                        "shots": len(data["shots"]),
                        "table": calibration.get("table"),
                        "fov_deg": calibration.get("assumed_horizontal_fov_deg"),
                    }
                )
        return listed

    @app.get("/api/calibrations", tags=["files"])
    def calibrations() -> list[dict[str, Any]]:
        """Camera and table calibrations in the data directory."""
        listed = []
        for found in sorted(data_dir.glob("*.json")):
            name = data_name(data_dir, found)
            try:
                table = calib.load_calibration(found)
                in_use = name == engine.calibration_file
                listed.append(
                    {
                        "file": name,
                        "kind": "table",
                        "table": table.table.name,
                        "created_at": table.created_at,
                        "in_use": in_use,
                    }
                )
                continue
            except (calib.CalibrationFileError, KeyError, ValueError, TypeError):
                pass
            try:
                intrinsics = calib.load_intrinsics(found)
                listed.append(
                    {"file": name, "kind": "camera", "image_size": list(intrinsics.image_size)}
                )
            except (calib.CalibrationFileError, KeyError, ValueError, TypeError):
                continue
        return listed

    # Calibration in use.

    @app.get("/api/calibration", tags=["calibration"])
    def get_calibration() -> dict[str, Any] | None:
        current = engine.calibration
        if current is None:
            return None
        return {
            "file": engine.calibration_file,
            "table": {
                "name": current.table.name,
                "length_mm": current.table.length_mm,
                "width_mm": current.table.width_mm,
            },
            "image_size": list(current.intrinsics.image_size),
            "image_corners_px": current.image_corners.tolist(),
            "camera_height_mm": round(current.pose.height_mm, 1),
            "tilt_deg": round(current.pose.tilt_deg, 2),
            "drift": engine.drift,
        }

    @app.put("/api/calibration", tags=["calibration"])
    def put_calibration(choice: CalibrationChoice) -> dict[str, Any] | None:
        """Play with another saved table calibration."""
        path(choice.file)
        engine.call(lambda: engine.use_calibration(choice.file))
        return get_calibration()

    @app.get("/api/calibration/projection", tags=["calibration"])
    def projection() -> dict[str, Any]:
        """A homography from table millimetres (at ball-centre height) to camera pixels."""
        current = engine.calibration
        if current is None:
            raise HTTPException(409, "not calibrated")
        return {
            "homography": ball_plane_homography(current).tolist(),
            "height_mm": BALL_RADIUS_MM,
            "image_size": list(current.intrinsics.image_size),
            "table_mm": [current.table.length_mm, current.table.width_mm],
        }

    # Calibration, step by step.

    @app.post("/api/setup/camera", tags=["setup"])
    def camera_start(start: CameraSetup) -> dict[str, Any]:
        """Start calibrating the camera with a printed checkerboard."""
        try:
            columns, rows = (int(n) for n in start.pattern.lower().split("x"))
        except ValueError as error:
            raise HTTPException(400, "pattern must look like 9x6") from error
        setup.camera = CameraSession((columns, rows), start.square_mm)
        return {"pattern": [columns, rows], "square_mm": start.square_mm, "views": 0}

    @app.post("/api/setup/camera/grab", tags=["setup"])
    def camera_grab() -> dict[str, Any]:
        """Look for the board in the current frame and keep the view if it is there."""
        session = _camera_session(setup)
        return session.grab(engine.current_image())

    @app.post("/api/setup/camera/finish", tags=["setup"])
    def camera_finish(finish: CameraFinish | None = None) -> dict[str, Any]:
        """Calibrate from the grabbed views and save the camera intrinsics."""
        session = _camera_session(setup)
        out = path((finish or CameraFinish()).out, exists=False)
        intrinsics = session.finish()
        calib.save_intrinsics(intrinsics, out)
        setup.camera = None
        return {
            "file": data_name(data_dir, out),
            "fx": intrinsics.fx,
            "fy": intrinsics.fy,
            "rms_error_px": intrinsics.rms_error,
        }

    @app.delete("/api/setup/camera", tags=["setup"])
    def camera_cancel() -> dict[str, Any]:
        setup.camera = None
        return {"cancelled": True}

    @app.post("/api/setup/table/detect", tags=["setup"])
    def table_detect(detect: TableDetect | None = None) -> dict[str, Any]:
        """Find the playfield in the current frame and estimate the table size."""
        intrinsics = calib.load_intrinsics(path((detect or TableDetect()).intrinsics))
        setup.proposal = propose_table(engine.current_image(), intrinsics)
        return setup.proposal.as_dict()

    @app.post("/api/setup/table/accept", tags=["setup"])
    def table_accept(accept: TableAccept) -> dict[str, Any] | None:
        """Build and save the table calibration, and play with it."""
        intrinsics = calib.load_intrinsics(path(accept.intrinsics))
        if accept.corners_px is not None:
            corners, source = np.array(accept.corners_px), calib.CornerSource.MANUAL
        elif setup.proposal is not None and setup.proposal.corners_px is not None:
            corners, source = setup.proposal.corners_px, calib.CornerSource.AUTO
        else:
            raise HTTPException(409, "detect the table first, or give four corners")
        size_name = accept.size or (
            setup.proposal.size.name if setup.proposal and setup.proposal.size else None
        )
        if size_name is None:
            raise HTTPException(400, "the table size is unknown; give 7ft, 8ft or 9ft")
        result = accept_table(corners, intrinsics, size_by_name(size_name), source)
        out = path(accept.out, exists=False)
        calib.save_calibration(result, out)
        name = data_name(data_dir, out)
        engine.call(lambda: engine.use_calibration(name, result))
        setup.proposal = None
        return get_calibration()

    # Jobs.

    @app.post("/api/jobs/replay", tags=["jobs"])
    def replay_job(request: ReplayJob) -> dict[str, Any]:
        """Score labelled clips in the background (``pooltrace replay``)."""
        clips = [path(clip) for clip in request.clips]
        labels = path(request.labels)
        calibration = path(request.calibration) if request.calibration else None
        profile = path(request.profile) if request.profile else None
        settings = engine.settings

        options = jobs_mod.ReplayOptions(
            labels=labels,
            elevation_deg=request.cue_elevation_deg or settings.cue_elevation_deg,
            model=request.model or settings.model,
            profile=profile,
            calibration=calibration,
            fov_deg=request.fov,
        )

        def work(job: jobs_mod.Job) -> str:
            return jobs_mod.replay_clips(clips, options, jobs_mod.progress_of(job))

        return job_runner.submit("replay", work).as_dict()

    @app.post("/api/jobs/measure-table", tags=["jobs"])
    def measure_job(request: MeasureJob) -> dict[str, Any]:
        """Measure a table from clips in the background (``pooltrace measure-table``)."""
        clips = [path(clip) for clip in request.clips]
        out = path(request.out, exists=False)
        base = path(request.profile) if request.profile else None
        calibration = path(request.calibration) if request.calibration else None
        size_by_name(request.table)

        options = jobs_mod.MeasureOptions(
            out=out,
            fov_deg=request.fov,
            table=request.table,
            name=request.name,
            base=base,
            calibration=calibration,
        )

        def work(job: jobs_mod.Job) -> str:
            report, profile = jobs_mod.measure_clips(clips, options, jobs_mod.progress_of(job))
            job.result = {
                "profile": data_name(data_dir, out),
                "name": profile.name,
                "rolling_resistance": profile.rolling_resistance,
                "cushion_restitution": profile.cushion_restitution,
            }
            return report

        return job_runner.submit("measure-table", work).as_dict()

    @app.get("/api/jobs", tags=["jobs"])
    def list_jobs() -> list[dict[str, Any]]:
        return [job.as_dict() for job in job_runner.all()]

    @app.get("/api/jobs/{job_id}", tags=["jobs"])
    def get_job(job_id: str) -> dict[str, Any]:
        job = job_runner.get(job_id)
        if job is None:
            raise HTTPException(404, "no such job")
        return job.as_dict()

    # Streams.

    @app.websocket("/ws/state")
    async def state_stream(socket: WebSocket, frames: int | None = None) -> None:
        """Every processed frame's live state as JSON (``state.state_message``)."""
        await socket.accept()
        last, sent = -1, 0
        try:
            while frames is None or sent < frames:
                snapshot = await asyncio.to_thread(engine.wait_for, last, STREAM_WAIT_S)
                if snapshot is None:
                    if engine.state in FINISHED:
                        break
                    continue
                last = snapshot.frame
                await socket.send_json(state_message(snapshot))
                sent += 1
            await socket.close()
        except WebSocketDisconnect:
            return

    def mjpeg(
        render: Callable[[Snapshot], np.ndarray],
        width: int | None,
        fps: float | None,
        frames: int | None,
    ) -> StreamingResponse:
        async def parts() -> AsyncIterator[bytes]:
            last, sent, next_at = -1, 0, 0.0
            while frames is None or sent < frames:
                snapshot = await asyncio.to_thread(engine.wait_for, last, STREAM_WAIT_S)
                if snapshot is None:
                    if engine.state in FINISHED:
                        return
                    continue
                last = snapshot.frame
                if fps and snapshot.captured_s < next_at:
                    continue
                next_at = snapshot.captured_s + (1.0 / fps if fps else 0.0)
                jpeg = await asyncio.to_thread(encode_jpeg, render(snapshot), width)
                header = (
                    f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                    f"Content-Length: {len(jpeg)}\r\n\r\n"
                )
                yield header.encode() + jpeg + b"\r\n"
                sent += 1

        return StreamingResponse(
            parts(), media_type=f"multipart/x-mixed-replace; boundary={BOUNDARY}"
        )

    @app.get("/stream/raw.mjpg", tags=["video"], response_class=StreamingResponse)
    def raw_stream(
        width: WidthQuery = None, fps: FpsQuery = None, frames: FramesQuery = None
    ) -> StreamingResponse:
        """The camera image as MJPEG."""
        return mjpeg(lambda snapshot: snapshot.image, width, fps, frames)

    @app.get("/stream/overlay.mjpg", tags=["video"], response_class=StreamingResponse)
    def overlay_stream(
        width: WidthQuery = None, fps: FpsQuery = None, frames: FramesQuery = None
    ) -> StreamingResponse:
        """The camera image with the balls and the prediction drawn, as ``pooltrace run``."""
        return mjpeg(lambda snapshot: render_overlay(engine, snapshot), width, fps, frames)

    if app_dir is not None:
        app.mount("/", StaticFiles(directory=app_dir), name="app")
    return app


def render_overlay(engine: Engine, snapshot: Snapshot) -> np.ndarray:
    """The camera view of ``pooltrace run`` for one snapshot."""
    calibration = engine.calibration
    if calibration is None or snapshot.table is None:
        return snapshot.image
    views = render_live_views(snapshot.image, calibration, state=snapshot.table)
    if snapshot.overlay is not None:
        views = add_shot_overlay(views, calibration, snapshot.overlay)
    return views[0]


def encode_jpeg(image: np.ndarray, width: int | None = None) -> bytes:
    if width is not None and width < image.shape[1]:
        height = round(image.shape[0] * width / image.shape[1])
        image = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        msg = "could not encode a frame"
        raise EngineError(msg)
    return data.tobytes()


def ball_plane_homography(calibration: calib.Calibration) -> np.ndarray:
    """Table millimetres at ball-centre height to camera pixels, fitted to the camera model
    over a grid on the playfield (exact for a lens without distortion)."""
    length, width = calibration.table.length_mm, calibration.table.width_mm
    xs, ys = np.meshgrid(
        np.linspace(0, length, PROJECTION_GRID), np.linspace(0, width, PROJECTION_GRID)
    )
    table = np.column_stack([xs.ravel(), ys.ravel()])
    pixels = camera_projection(calibration)(table, BALL_RADIUS_MM)
    matrix, _ = cv2.findHomography(table, pixels)
    return np.asarray(matrix / matrix[2, 2], dtype=np.float64)


def _camera_session(setup: _Setup) -> CameraSession:
    if setup.camera is None:
        raise HTTPException(409, "start camera calibration first (POST /api/setup/camera)")
    return setup.camera


def _profile_entry(file: str | None, profile: Any) -> dict[str, Any]:
    return {
        "file": file,
        "name": profile.name,
        "table_mm": [profile.length_mm, profile.width_mm],
        "rolling_resistance": profile.rolling_resistance,
        "cushion_restitution": profile.cushion_restitution,
    }


def _public_files(app_dir: Path | None) -> Callable[[str], bool]:
    """Whether a request path is one of the built app's own files (served without the
    token): ``/`` and files inside ``app_dir``, never the API, streams or schema."""

    def public(path: str) -> bool:
        if app_dir is None or path.startswith(PROTECTED_PREFIXES):
            return False
        if path == "/":
            return True
        target = Path(os.path.normpath(app_dir / path.lstrip("/")))
        return target.is_relative_to(app_dir) and target.is_file()

    return public


def _walk(root: Path) -> list[Path]:
    """Files under ``root``, following linked folders and skipping hidden ones."""
    found = []
    for folder, folders, files in os.walk(os.path.normpath(root.absolute()), followlinks=True):
        folders[:] = [name for name in folders if not name.startswith(".")]
        found += [Path(folder) / name for name in files if not name.startswith(".")]
    return found


def _timestamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")
