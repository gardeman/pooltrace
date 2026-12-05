"""Synthetic camera and scene rendering, giving ground truth for calibration and ball tests."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace.intrinsics import Intrinsics
from pooltrace.table import BALL_RADIUS_MM

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pooltrace.types import FloatArray, Image

IMAGE_SIZE = (1280, 720)
BACKGROUND = (40, 40, 40)
RAIL = (30, 60, 110)
CLOTH = (40, 140, 40)
BALL = (235, 235, 235)
RAIL_MM = 150.0
WHITE = (235, 235, 235)
SHADOW_SHADE = 0.5
"""Cloth brightness under a ball's contact shadow."""
SILHOUETTE_POINTS = 72
CUSHION_NOSE_MM = 36.0
"""Height of the cushion nose above the bed."""
CUSHION_WIDTH_MM = 50.0
CUSHION_UNDERCUT_MM = 15.0
"""How far behind the nose the cushion face meets the bed."""
CUSHION_FACE_SHADE = 0.65
UNDERCUT_SHADE = 0.45
"""Cloth brightness in the shade under the cushion nose."""
SHAFT = (150, 195, 230)
"""BGR of a maple cue shaft."""
FERRULE = (240, 240, 240)
CUE_TIP = (170, 110, 60)
SKIN = (140, 165, 215)
CUE_SHADOW_SHADE = 0.6
SUBPIXEL_SHIFT = 4
SUPERSAMPLE = 4
"""Scenes are drawn this many times larger and averaged down, so edges are anti-aliased
by exact pixel coverage (``LINE_AA`` fills sit about 0.7 px outside the polygon)."""


@dataclass(frozen=True)
class BallStyle:
    """How a synthetic ball is drawn: a solid colour with a white number spot, or a
    white ball with a coloured band (stripe)."""

    colour: tuple[int, int, int]
    """BGR."""
    striped: bool = False
    band_angle_deg: float = 30.0


@dataclass(frozen=True)
class CueStick:
    """A cue aimed at a ball: its axis passes through the ball centre, descending towards
    it at ``elevation_deg``, with the tip ``gap_mm`` short of the ball."""

    ball_mm: tuple[float, float]
    aim_deg: float
    """Horizontal aim direction (from +x towards +y)."""
    elevation_deg: float = 10.0
    gap_mm: float = 25.0
    length_mm: float = 1450.0
    tip_radius_mm: float = 6.5
    butt_radius_mm: float = 15.0
    hand: bool = True
    """A bridge hand on the cloth under the shaft."""
    hand_mm: float = 200.0
    """How far behind the tip the bridge hand is."""
    shadow: bool = False
    """A shadow on the cloth, cast by a lamp up and to the side."""
    shadow_offset: tuple[float, float] = (0.35, 0.25)
    """Shadow displacement on the cloth per millimetre of height."""

    @property
    def direction(self) -> FloatArray:
        angle = math.radians(self.aim_deg)
        return np.array([math.cos(angle), math.sin(angle)])

    def axis_point(self, back_mm: float) -> FloatArray:
        """The 3D axis point ``back_mm`` behind the ball centre (up is negative z)."""
        elevation = math.radians(self.elevation_deg)
        horizontal = np.array(self.ball_mm) - back_mm * math.cos(elevation) * self.direction
        return np.array(
            [horizontal[0], horizontal[1], -BALL_RADIUS_MM - back_mm * math.sin(elevation)]
        )


CUE_STYLE = BallStyle(WHITE)
_SOLID_COLOURS: tuple[tuple[int, int, int], ...] = (
    (20, 200, 235),  # 1 yellow
    (190, 70, 20),  # 2 blue
    (35, 35, 210),  # 3 red
    (120, 40, 90),  # 4 purple
    (20, 120, 240),  # 5 orange
    (50, 110, 20),  # 6 green
    (35, 25, 120),  # 7 maroon
)
OBJECT_STYLES: tuple[BallStyle, ...] = (
    *(BallStyle(colour) for colour in _SOLID_COLOURS),
    BallStyle((25, 25, 25)),  # 8 black
    *(
        BallStyle(colour, striped=True, band_angle_deg=25.0 * index)
        for index, colour in enumerate(_SOLID_COLOURS)
    ),
)
"""The fifteen object balls, 1 to 15."""


def true_intrinsics(fx: float = 900.0, fy: float = 905.0) -> Intrinsics:
    width, height = IMAGE_SIZE
    matrix = np.array(
        [[fx, 0.0, width / 2 + 7.0], [0.0, fy, height / 2 - 5.0], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )
    return Intrinsics(matrix, np.zeros(5), IMAGE_SIZE, rms_error=0.0)


HD_IMAGE_SIZE = (1920, 1080)


def hd_intrinsics(fx: float = 1370.0) -> Intrinsics:
    """A 1080p webcam with about a 70 degree horizontal field of view, like the table's."""
    width, height = HD_IMAGE_SIZE
    matrix = np.array(
        [[fx, 0.0, width / 2 - 6.0], [0.0, fx, height / 2 + 4.0], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )
    return Intrinsics(matrix, np.zeros(5), HD_IMAGE_SIZE, rms_error=0.0)


@dataclass(frozen=True)
class SyntheticCamera:
    """A camera looking at a target point, with the table frame as world frame."""

    intrinsics: Intrinsics
    rotation: FloatArray
    """World-to-camera rotation."""
    centre: FloatArray
    """Camera position in world (table) coordinates, mm."""

    @property
    def rvec(self) -> FloatArray:
        vector, _ = cv2.Rodrigues(self.rotation)
        return np.asarray(vector, dtype=np.float64).reshape(3)

    @property
    def tvec(self) -> FloatArray:
        return np.asarray(-self.rotation @ self.centre, dtype=np.float64)

    @property
    def height_mm(self) -> float:
        return abs(float(self.centre[2]))

    @property
    def tilt_deg(self) -> float:
        return math.degrees(math.acos(abs(float(self.rotation[2, 2]))))

    def project(self, points: FloatArray) -> FloatArray:
        points3 = np.atleast_2d(points).astype(np.float64)
        if points3.shape[1] == 2:
            points3 = np.column_stack([points3, np.zeros(len(points3))])
        projected, _ = cv2.projectPoints(
            points3,
            self.rvec,
            self.tvec,
            self.intrinsics.camera_matrix,
            self.intrinsics.dist_coeffs,
        )
        return np.asarray(projected, dtype=np.float64).reshape(-1, 2)


def look_at(intrinsics: Intrinsics, centre: FloatArray, target: FloatArray) -> SyntheticCamera:
    """A camera at ``centre`` looking at ``target``, with image x along table x."""
    z_axis = target - centre
    z_axis = z_axis / np.linalg.norm(z_axis)
    x_axis = np.array([1.0, 0.0, 0.0]) - z_axis[0] * z_axis
    x_axis = x_axis / np.linalg.norm(x_axis)
    y_axis = np.cross(z_axis, x_axis)
    rotation = np.vstack([x_axis, y_axis, z_axis])
    return SyntheticCamera(intrinsics, rotation, centre.astype(np.float64))


def angled_camera(
    length_mm: float,
    width_mm: float,
    height_mm: float = 2500.0,
    offset_mm: float = 900.0,
    intrinsics: Intrinsics | None = None,
) -> SyntheticCamera:
    """A ceiling camera above and beyond one long side, looking at the table centre.

    The camera sits on the negative z side so the table corners, in table order,
    appear clockwise from the top-left in the image.
    """
    centre = np.array([length_mm / 2 + 120.0, width_mm + offset_mm, -height_mm])
    target = np.array([length_mm / 2, width_mm / 2, 0.0])
    return look_at(intrinsics or true_intrinsics(), centre, target)


def _supersampled(points: FloatArray) -> FloatArray:
    """Image points in the supersampled canvas, keeping pixel centres aligned."""
    return (points + 0.5) * SUPERSAMPLE - 0.5


def _fill(canvas: Image, polygon: FloatArray, colour: tuple[int, int, int]) -> None:
    scaled = _supersampled(polygon) * (1 << SUBPIXEL_SHIFT)
    points = np.round(scaled).astype(np.int32).reshape(-1, 1, 2)
    cv2.fillPoly(canvas, [points], colour, lineType=cv2.LINE_8, shift=SUBPIXEL_SHIFT)


def ball_outline(camera: SyntheticCamera, centre_mm: FloatArray) -> FloatArray:
    """Image outline of a ball (a sphere at ball height), from its tangent cone."""
    centre3 = np.array([centre_mm[0], centre_mm[1], -BALL_RADIUS_MM])
    towards = camera.centre - centre3
    distance = float(np.linalg.norm(towards))
    axis = towards / distance
    circle_centre = centre3 + axis * BALL_RADIUS_MM**2 / distance
    circle_radius = BALL_RADIUS_MM * math.sqrt(1 - (BALL_RADIUS_MM / distance) ** 2)
    first = np.cross(axis, [0.0, 0.0, 1.0])
    first /= np.linalg.norm(first)
    second = np.cross(axis, first)
    angles = np.linspace(0, 2 * np.pi, SILHOUETTE_POINTS, endpoint=False)
    points = circle_centre + circle_radius * (
        np.cos(angles)[:, None] * first + np.sin(angles)[:, None] * second
    )
    return camera.project(points)


def _clip_to_band(
    polygon: FloatArray, centre: FloatArray, normal: FloatArray, half: float
) -> FloatArray:
    """Part of a convex polygon within ``half`` of a line through ``centre``.

    Sutherland-Hodgman clipping against the two sides of the band.
    """
    result = polygon
    for sign in (1.0, -1.0):
        clipped: list[FloatArray] = []
        count = len(result)
        for index in range(count):
            current, following = result[index], result[(index + 1) % count]
            inside_now = sign * float((current - centre) @ normal) <= half
            inside_next = sign * float((following - centre) @ normal) <= half
            if inside_now:
                clipped.append(current)
            if inside_now != inside_next:
                a = sign * float((current - centre) @ normal) - half
                b = sign * float((following - centre) @ normal) - half
                clipped.append(current + (following - current) * a / (a - b))
        result = np.array(clipped) if clipped else np.zeros((0, 2))
    return result


def _draw_ball(
    canvas: Image, camera: SyntheticCamera, centre_mm: FloatArray, style: BallStyle
) -> None:
    outline = ball_outline(camera, centre_mm)
    centre_px = camera.project(np.array([centre_mm[0], centre_mm[1], -BALL_RADIUS_MM]))[0]
    radius_px = float(np.mean(np.hypot(*(outline - centre_px).T)))
    if style.striped:
        _fill(canvas, outline, WHITE)
        angle = math.radians(style.band_angle_deg)
        normal = np.array([-math.sin(angle), math.cos(angle)])
        band = _clip_to_band(outline, centre_px, normal, 0.45 * radius_px)
        if len(band) >= 3:
            _fill(canvas, band, style.colour)
    else:
        _fill(canvas, outline, style.colour)
        if style.colour != WHITE:
            spot = centre_px + 0.3 * radius_px * np.array([0.6, 0.8])
            angles = np.linspace(0, 2 * np.pi, 24, endpoint=False)
            _fill(
                canvas,
                spot + 0.3 * radius_px * np.column_stack([np.cos(angles), np.sin(angles)]),
                WHITE,
            )
    highlight = centre_px - 0.35 * radius_px * np.array([0.5, 0.85])
    angles = np.linspace(0, 2 * np.pi, 16, endpoint=False)
    _fill(
        canvas,
        highlight + 0.12 * radius_px * np.column_stack([np.cos(angles), np.sin(angles)]),
        (250, 250, 250),
    )


def _draw_shadow(
    canvas: Image, camera: SyntheticCamera, centre_mm: FloatArray, cloth: tuple[int, int, int]
) -> None:
    angles = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    footprint = np.column_stack(
        [
            centre_mm[0] + 0.95 * BALL_RADIUS_MM * np.cos(angles),
            centre_mm[1] + 0.95 * BALL_RADIUS_MM * np.sin(angles),
        ]
    )
    shade = tuple(round(channel * SHADOW_SHADE) for channel in cloth)
    _fill(canvas, camera.project(footprint), (shade[0], shade[1], shade[2]))


def _cue_band(camera: SyntheticCamera, axis: FloatArray, radii: FloatArray) -> FloatArray:
    """Image silhouette of a tapered cylinder along 3D axis points (a closed polygon)."""
    centres = camera.project(axis)
    depth = (camera.rotation @ (axis - camera.centre).T)[2]
    focal = float(camera.intrinsics.camera_matrix[0, 0])
    along = np.gradient(centres, axis=0)
    along /= np.hypot(*along.T)[:, None]
    normal = np.column_stack([-along[:, 1], along[:, 0]])
    half = (focal * radii / depth)[:, None]
    return np.vstack([centres + half * normal, (centres - half * normal)[::-1]])


def _draw_cue(
    canvas: Image, camera: SyntheticCamera, cue: CueStick, cloth: tuple[int, int, int]
) -> None:
    start = BALL_RADIUS_MM + cue.gap_mm
    back = np.linspace(start, start + cue.length_mm, 120)
    radii = cue.tip_radius_mm + (back - start) / cue.length_mm * (
        cue.butt_radius_mm - cue.tip_radius_mm
    )
    axis = np.array([cue.axis_point(b) for b in back])
    if cue.shadow:
        height = -axis[:, 2]
        ground = axis[:, :2] + height[:, None] * np.array(cue.shadow_offset)
        shade = tuple(round(channel * CUE_SHADOW_SHADE) for channel in cloth)
        _fill(canvas, _cue_band(camera, np.column_stack([ground, np.zeros(len(ground))]),
                                radii * 1.4), (shade[0], shade[1], shade[2]))  # fmt: skip
    if cue.hand:
        centre = np.array(cue.ball_mm) - (start + cue.hand_mm) * cue.direction
        side = np.array([-cue.direction[1], cue.direction[0]])
        angles = np.linspace(0, 2 * np.pi, 36, endpoint=False)
        palm = (
            centre
            + 55.0 * np.cos(angles)[:, None] * cue.direction
            + 45.0 * np.sin(angles)[:, None] * side
            - 30.0 * side
        )
        _fill(canvas, camera.project(palm), SKIN)
    _fill(canvas, _cue_band(camera, axis, radii), SHAFT)
    for length, colour in ((25.0, FERRULE), (10.0, CUE_TIP)):
        near = np.linspace(start, start + length, 6)
        near_axis = np.array([cue.axis_point(b) for b in near])
        near_radii = np.full(len(near), cue.tip_radius_mm)
        _fill(canvas, _cue_band(camera, near_axis, near_radii), colour)


def _draw_cushions(
    canvas: Image,
    camera: SyntheticCamera,
    length_mm: float,
    width_mm: float,
    cloth: tuple[int, int, int],
) -> None:
    """Cloth-covered cushions around the bed: a sloping face, visible where it faces the
    camera, and a flat top at nose height. Up is towards the camera (negative z)."""
    up = -CUSHION_NOSE_MM
    # (nose start, nose end, outward unit vector) per side
    sides = [
        (np.array([0.0, 0.0]), np.array([length_mm, 0.0]), np.array([0.0, -1.0])),
        (np.array([length_mm, 0.0]), np.array([length_mm, width_mm]), np.array([1.0, 0.0])),
        (np.array([length_mm, width_mm]), np.array([0.0, width_mm]), np.array([0.0, 1.0])),
        (np.array([0.0, width_mm]), np.array([0.0, 0.0]), np.array([-1.0, 0.0])),
    ]
    face_colour = tuple(round(channel * CUSHION_FACE_SHADE) for channel in cloth)
    shade = tuple(round(channel * UNDERCUT_SHADE) for channel in cloth)
    margin = CUSHION_UNDERCUT_MM
    undercut = np.array(
        [
            [-margin, -margin],
            [length_mm + margin, -margin],
            [length_mm + margin, width_mm + margin],
            [-margin, width_mm + margin],
        ]
    )
    _fill(canvas, camera.project(undercut), (shade[0], shade[1], shade[2]))
    bed = np.array([[0.0, 0.0], [length_mm, 0.0], [length_mm, width_mm], [0.0, width_mm]])
    _fill(canvas, camera.project(bed), cloth)

    def lifted(point: FloatArray, height: float) -> FloatArray:
        return np.array([point[0], point[1], height])

    for start, end, outward in sides:
        nose_mid = lifted((start + end) / 2, up)
        if float((camera.centre - nose_mid)[:2] @ outward) < 0:  # face looks at the camera
            base = CUSHION_UNDERCUT_MM * outward
            face = np.array(
                [
                    lifted(start, up),
                    lifted(end, up),
                    lifted(end + base, 0.0),
                    lifted(start + base, 0.0),
                ]
            )
            _fill(canvas, camera.project(face), (face_colour[0], face_colour[1], face_colour[2]))
    for start, end, outward in sides:
        back = CUSHION_WIDTH_MM * outward
        top = np.array(
            [lifted(start, up), lifted(end, up), lifted(end + back, up), lifted(start + back, up)]
        )
        _fill(canvas, camera.project(top), cloth)


def render_table(
    camera: SyntheticCamera,
    length_mm: float,
    width_mm: float,
    balls: FloatArray | None = None,
    *,
    styles: Sequence[BallStyle] | None = None,
    cushions: bool = False,
    cloth: tuple[int, int, int] = CLOTH,
    cue: CueStick | None = None,
    seed: int = 0,
) -> Image:
    """Render the playfield, rails and optional balls (Nx2 table mm) with noise and shading.

    Balls are drawn with their true perspective outline, a contact shadow and a
    highlight; ``styles`` gives each ball's look (default: all white, like a cue ball).
    With ``cushions``, cloth-covered cushions surround the bed, as on a real table.
    A ``cue`` is drawn last, above the balls.
    """
    width, height = camera.intrinsics.image_size
    canvas = np.full((height * SUPERSAMPLE, width * SUPERSAMPLE, 3), BACKGROUND, dtype=np.uint8)
    rail = np.array(
        [
            [-RAIL_MM, -RAIL_MM],
            [length_mm + RAIL_MM, -RAIL_MM],
            [length_mm + RAIL_MM, width_mm + RAIL_MM],
            [-RAIL_MM, width_mm + RAIL_MM],
        ]
    )
    _fill(canvas, camera.project(rail), RAIL)
    playfield = np.array([[0.0, 0.0], [length_mm, 0.0], [length_mm, width_mm], [0.0, width_mm]])
    _fill(canvas, camera.project(playfield), cloth)
    if cushions:
        _draw_cushions(canvas, camera, length_mm, width_mm, cloth)
    if balls is not None:
        positions = np.atleast_2d(balls)
        looks = list(styles) if styles is not None else [CUE_STYLE] * len(positions)
        for position in positions:
            _draw_shadow(canvas, camera, position, cloth)
        # Draw far balls first so nearer ones overlap them, as the camera sees them.
        order = np.argsort(
            [-np.linalg.norm(camera.centre[:2] - position) for position in positions]
        )
        for index in order:
            _draw_ball(canvas, camera, positions[index], looks[index])
    if cue is not None:
        _draw_cue(canvas, camera, cue, cloth)
    image = cv2.resize(canvas, (width, height), interpolation=cv2.INTER_AREA)
    shading = np.linspace(0.85, 1.1, width, dtype=np.float64)[None, :, None]
    rng = np.random.default_rng(seed)
    noisy = image.astype(np.float64) * shading + rng.normal(0.0, 4.0, image.shape)
    return np.clip(noisy, 0, 255).astype(np.uint8)


def checkerboard_image(
    pattern: tuple[int, int], square_mm: float, px_per_mm: float
) -> tuple[Image, FloatArray]:
    """A checkerboard with a white margin, and the board-mm to image-px homography.

    The board's first inner corner is at board coordinates (0, 0) mm.
    """
    columns, rows = pattern
    squares_x, squares_y = columns + 1, rows + 1
    margin_mm = square_mm
    width_mm = squares_x * square_mm + 2 * margin_mm
    height_mm = squares_y * square_mm + 2 * margin_mm
    size = (round(width_mm * px_per_mm), round(height_mm * px_per_mm))
    board = np.full((size[1], size[0]), 255, dtype=np.uint8)
    square_px = square_mm * px_per_mm
    margin_px = margin_mm * px_per_mm
    for row in range(squares_y):
        for column in range(squares_x):
            if (row + column) % 2 == 0:
                x0 = round(margin_px + column * square_px)
                y0 = round(margin_px + row * square_px)
                board[y0 : round(y0 + square_px), x0 : round(x0 + square_px)] = 0
    origin_mm = margin_mm + square_mm
    mm_to_px = np.array(
        [
            [px_per_mm, 0.0, origin_mm * px_per_mm],
            [0.0, px_per_mm, origin_mm * px_per_mm],
            [0.0, 0.0, 1.0],
        ]
    )
    return board, mm_to_px


def render_checkerboard_views(
    intrinsics: Intrinsics, pattern: tuple[int, int], square_mm: float, count: int = 12
) -> list[Image]:
    """Views of a checkerboard at varied poses, rendered with exact intrinsics."""
    board, mm_to_px = checkerboard_image(pattern, square_mm, px_per_mm=4.0)
    rng = np.random.default_rng(1)
    columns, rows = pattern
    board_centre = np.array([(columns - 1) * square_mm / 2, (rows - 1) * square_mm / 2, 0.0])
    width, height = intrinsics.image_size
    views: list[Image] = []
    for index in range(count):
        angles = np.radians(rng.uniform(-35, 35, size=3))
        angles[2] = np.radians(rng.uniform(-20, 20))
        rotation, _ = cv2.Rodrigues(angles)
        distance = rng.uniform(450, 700)
        shift = np.array([rng.uniform(-90, 90), rng.uniform(-50, 50), distance])
        translation = shift - rotation @ board_centre
        extrinsic = np.column_stack([rotation[:, 0], rotation[:, 1], translation])
        board_mm_to_image = intrinsics.camera_matrix @ extrinsic
        board_px_to_image = board_mm_to_image @ np.linalg.inv(mm_to_px)
        view = cv2.warpPerspective(
            board, board_px_to_image, (width, height), flags=cv2.INTER_AREA, borderValue=128
        )
        noise = np.random.default_rng(index).normal(0.0, 2.0, view.shape)
        noisy = np.clip(view.astype(np.float64) + noise, 0, 255).astype(np.uint8)
        views.append(np.asarray(cv2.cvtColor(noisy, cv2.COLOR_GRAY2BGR), dtype=np.uint8))
    return views
