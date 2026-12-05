"""Ball detection and cue-ball classification in table coordinates (ADR-0005).

The camera frame is warped onto the plane through the ball centres, one ball radius
above the cloth, so every ball centre lands at its table position. Seen from an
angled camera a ball's outline on that plane is an ellipse, stretched away from the
point below the camera by a known amount, so each ball is fitted with the ellipse
expected at its own position:

1. A foreground mask marks pixels that differ from the local cloth colour.
2. Peaks of the mask's distance transform give candidate centres.
3. Each candidate is moved to where its expected ellipse is best covered by the mask,
   while a ring just outside it, on every side but the camera side, is cloth. A ball's
   shadow lies on the camera side in this view, so it is ignored rather than pulling
   the centre towards the camera.
4. Candidates are accepted best first. Balls already accepted are treated as known,
   so touching neighbours do not count against a ball's ring; regions that no set of
   ball outlines explains, such as a hand on the cloth, never pass the ring test.
5. Finally each ball is refitted with every other ball masked out.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from pooltrace.table import BALL_RADIUS_MM

if TYPE_CHECKING:
    from numpy.typing import NDArray

    from pooltrace.calibration import Calibration
    from pooltrace.types import FloatArray, Image

PX_PER_MM = 0.5
"""Resolution of the ball-plane view; a ball is about 29 px across."""
CLOTH_SCALE = 0.25
CLOTH_SIGMA = 8.0
"""Smoothing (pixels of the quarter-size view, about 64 mm) of the local cloth estimate,
so it follows the lamp's fall-off but not individual balls."""
MIN_CLOTH_WEIGHT = 1e-3
"""Below this smoothed weight there is no cloth nearby and the median cloth is used."""
CLOTH_CHROMA_LIMIT = 8.0
"""Only pixels whose chromaticity is this close to the bed's median chromaticity feed
the cloth estimate. Cloth in light or shade qualifies; balls, hands, sleeves and the
cue do not, however large they are."""
CHROMA_THRESHOLD = 12.0
"""Chromaticity distance (normalised RGB x 255) from the cloth that marks a ball.
Shadows keep the cloth's chromaticity, so they stay below it."""
BRIGHT_RATIO = 1.35
DARK_RATIO = 0.35
"""Brightness relative to the cloth beyond which a pixel is a ball (white parts,
highlights, the black 8) even when its colour is close to the cloth."""
LAB_CHROMA_THRESHOLD = 14.0
LAB_BRIGHTER = 22.0
LAB_DARKER = -45.0
"""Lab differences from the cloth that also mark a ball; they fill dark balls whose
colour is close to the cloth, at the cost of including some shadow."""
CANDIDATE_DEPTH = 0.5
"""Smallest distance-transform value, as a share of the ball radius, for a candidate."""
SEARCH_PX = 8
"""How far (ball-plane pixels) a candidate may move while fitting."""
RING_INNER = 1.08
RING_OUTER = 1.4
CAMERA_SIDE = -0.3
"""Ring pixels further than this share of the long semi-axis towards the camera are
on the shadow side and are scored with the strict mask."""
MIN_FILL = 0.8
"""Smallest share of a ball's ellipse that must be foreground."""
MIN_RING_CLOTH_CANDIDATE = 0.65
"""Smallest share of a candidate's ring (excluding known balls) that must be cloth for
it to be accepted. Lenient, because in a cluster the first ball is scored before its
neighbours are known."""
MIN_RING_CLOTH = 0.72
"""Smallest share of a ball's ring that must be cloth once every other ball is known.
Balls score at least 0.82 on the labelled real stills and the renders, and 0.77 against
a cushion on the real clips (the dark gap under the nose and a dark contact shadow);
candidates on an arm or the cue whose neighbours have been dropped score lower."""
MIN_EDGE_DISTANCE = 0.6 * BALL_RADIUS_MM
"""A ball's centre is at least one radius from the cushion nose; the calibrated bed
edge can lie a little inside the nose, so allow some slack."""
MIN_SEPARATION = 1.7 * BALL_RADIUS_MM
"""Balls cannot overlap: centres closer than this are the same ball."""
MAX_UNEXPLAINED = 0.5
"""Largest area of a ball's blob in the strict mask, near the ball and as a share of
one ball's outline, that the accepted balls may leave uncovered. A hand, an arm or the
cue on the cloth leaves far more; balls touching only each other leave almost none."""
UNEXPLAINED_REACH = 2.5
"""How far from a ball (in long semi-axes) its blob's uncovered pixels are counted, so
a thin line along a cushion that a ball touches does not count against it."""
EXPLAINED_SCALE = 1.15
"""How far beyond its outline a ball explains strict-mask pixels (edges, highlights)."""
KNOWN_SCALE = 1.05
PAD_PX = 64
EDGE_MARGIN_MM = 5.0
"""Near the far cushions the ball-plane view looks past the bed onto the cushion face
(or the rail), which is neither ball nor cloth. A view pixel is left out of the
scores when its ray meets the cloth plane outside the playfield shrunk by this."""
"""Border added around the view so outlines near the edge can be fitted."""
OUTLINE_STEP_MM = 20.0
"""Outlines change slowly across the table, so they are cached on this grid."""
CANDIDATE_MERGE = 0.8
"""Distance-transform peaks closer than this share of the ball radius are one candidate."""
REFINE_ROUNDS = 2
CUE_INNER = 0.8
CUE_MAX_SATURATION = 60
CUE_MIN_VALUE = 150
CUE_MIN_WHITE = 0.85
"""Share of the inner ellipse that must be white for the whitest ball to be the cue
ball; striped balls seen from above stay well below it."""

_FOREGROUND = 1.0
_CLOTH = -1.0
_KNOWN = 0.0


@dataclass(frozen=True)
class Ball:
    """One detected ball."""

    position_mm: FloatArray
    """Centre in table coordinates (mm)."""
    is_cue: bool
    fill: float
    """Share of the ball's outline covered by foreground (0-1)."""
    ring_cloth: float
    """Share of the ring around the ball that is cloth (0-1)."""


@dataclass(frozen=True)
class _Outline:
    """A ball's expected outline on the ball plane, as boolean masks around its centre."""

    half: int
    inside: NDArray[np.bool_]
    ring: NDArray[np.bool_]
    near_ring: NDArray[np.bool_]
    """The part of the ring on the camera side."""
    cue_area: NDArray[np.bool_]
    semi_axes_px: tuple[float, float]
    angle_deg: float


@dataclass(frozen=True)
class _Labels:
    """Per-pixel scores (+1 ball, -1 cloth, 0 unknown) over the padded view.

    ``generous`` scores the inside of an outline and the ring around it, except on the
    camera side, where the ball's shadow falls: there ``strict`` scores the ring, so
    the shadow counts as cloth.
    """

    generous: NDArray[np.float32]
    strict: NDArray[np.float32]
    ring: NDArray[np.float32]
    """Scores for the ring away from the camera: ``generous`` on the bed, ``strict``
    past it, where the cushion face (cloth in shade) shows."""


class BallDetector:
    """Detects balls in camera frames for one calibration."""

    def __init__(self, calibration: Calibration, px_per_mm: float = PX_PER_MM) -> None:
        self.calibration = calibration
        self.px_per_mm = px_per_mm
        self.view_to_frame = ball_plane_homography(calibration, px_per_mm)
        self.frame_to_view = np.asarray(np.linalg.inv(self.view_to_frame), dtype=np.float64)
        table = calibration.table
        self.view_size = (round(table.length_mm * px_per_mm), round(table.width_mm * px_per_mm))
        centre = calibration.pose.camera_centre
        self._nadir_mm = np.asarray(centre[:2], dtype=np.float64)
        self._height_mm = abs(float(centre[2])) - BALL_RADIUS_MM
        self._outlines: dict[tuple[int, int], _Outline] = {}
        self._off_bed = self._off_bed_mask()

    def _off_bed_mask(self) -> NDArray[np.bool_]:
        """View pixels whose ray meets the cloth plane outside the playfield."""
        width, height = self.view_size
        ys, xs = np.mgrid[0:height, 0:width].astype(np.float64)
        points = np.stack([(xs + 0.5) / self.px_per_mm, (ys + 0.5) / self.px_per_mm], axis=-1)
        # Continue each ray from the ball plane down to the cloth, away from the camera.
        on_cloth = points + (points - self._nadir_mm) * (BALL_RADIUS_MM / self._height_mm)
        table = self.calibration.table
        margin = EDGE_MARGIN_MM
        inside = (
            (on_cloth[..., 0] >= margin)
            & (on_cloth[..., 0] <= table.length_mm - margin)
            & (on_cloth[..., 1] >= margin)
            & (on_cloth[..., 1] <= table.width_mm - margin)
        )
        return np.asarray(~inside, dtype=bool)

    @property
    def off_bed(self) -> NDArray[np.bool_]:
        """View pixels whose ray meets the cloth outside the playfield."""
        return self._off_bed

    def ball_plane_view(self, frame: Image) -> Image:
        """The frame warped onto the ball-centre plane (x right, y down, ``px_per_mm``)."""
        warped = cv2.warpPerspective(frame, self.frame_to_view, self.view_size)
        return np.asarray(warped, dtype=np.uint8)

    def outline(self, position_mm: FloatArray) -> _Outline:
        """The expected ellipse of a ball centred at ``position_mm``."""
        key = (round(position_mm[0] / OUTLINE_STEP_MM), round(position_mm[1] / OUTLINE_STEP_MM))
        cached = self._outlines.get(key)
        if cached is None:
            cached = self._outlines[key] = self._make_outline(np.array(key) * OUTLINE_STEP_MM)
        return cached

    def _make_outline(self, position_mm: FloatArray) -> _Outline:
        minor_mm, major_mm, direction = silhouette(position_mm, self._nadir_mm, self._height_mm)
        major, minor = major_mm * self.px_per_mm, minor_mm * self.px_per_mm
        half = math.ceil(major * RING_OUTER) + 1
        grid = np.mgrid[-half : half + 1, -half : half + 1].astype(np.float64)
        ys, xs = grid[0], grid[1]
        along = xs * direction[0] + ys * direction[1]
        across = -xs * direction[1] + ys * direction[0]
        rho = np.sqrt((along / major) ** 2 + (across / minor) ** 2)
        ring = (rho > RING_INNER) & (rho <= RING_OUTER)
        near = along < CAMERA_SIDE * major
        return _Outline(
            half=half,
            inside=rho <= 1.0,
            ring=ring & ~near,
            near_ring=ring & near,
            cue_area=rho <= CUE_INNER,
            semi_axes_px=(major, minor),
            angle_deg=math.degrees(math.atan2(direction[1], direction[0])),
        )

    def detect(self, frame: Image) -> list[Ball]:
        """All balls on the playfield in one camera frame."""
        return self.detect_view(self.ball_plane_view(frame), frame.shape[:2])

    def detect_view(self, view: Image, frame_shape: tuple[int, ...]) -> list[Ball]:
        """All balls in a ball-plane view of a frame of the given shape."""
        valid = cv2.warpPerspective(
            np.full(frame_shape[:2], 255, dtype=np.uint8), self.frame_to_view, self.view_size
        )
        # Parts of the table the camera does not see are unknown, not cloth.
        in_frame = cv2.erode(np.asarray(valid, dtype=np.uint8), np.ones((3, 3), np.uint8)) > 0
        generous, strict = foreground_masks(view, in_frame, in_frame & ~self._off_bed)
        generous_scores = _scores(generous, ~in_frame | self._off_bed)
        strict_scores = _scores(strict, ~in_frame)
        off_bed = np.pad(self._off_bed, PAD_PX, constant_values=False)
        labels = _Labels(
            generous=generous_scores,
            strict=strict_scores,
            ring=np.where(off_bed, strict_scores, generous_scores),
        )
        found = self._accept(labels, self._candidates(generous & ~self._off_bed))
        for _ in range(REFINE_ROUNDS):
            found = self._refit(labels, found)
        found = self._validate(labels, found)
        return self._classify(view, self._explained(strict & in_frame & ~self._off_bed, found))

    def _refit(
        self, labels: _Labels, found: list[tuple[FloatArray, float, float]]
    ) -> list[tuple[FloatArray, float, float]]:
        """Refit every ball with all the others known."""
        return [
            self._fit(self._with_known(labels, found, skip=index), centre)
            for index, (centre, _, _) in enumerate(found)
        ]

    def _explained(
        self, strict: NDArray[np.bool_], found: list[tuple[FloatArray, float, float]]
    ) -> list[tuple[FloatArray, float, float]]:
        """Drop balls in blobs that also hold something else (a hand, an arm, the cue).

        Each connected blob of the strict (shadow-free) mask must be covered by the
        outlines of the balls in it, apart from a small remainder.
        """
        if not found:
            return found
        _, blobs = cv2.connectedComponents(strict.astype(np.uint8), connectivity=8)
        covered = np.zeros(strict.shape, dtype=np.uint8)
        ball_area = 0.0
        for centre, _, _ in found:
            outline = self.outline(centre / self.px_per_mm)
            major, minor = outline.semi_axes_px
            ball_area = max(ball_area, math.pi * major * minor)
            cv2.ellipse(
                covered,
                (round(centre[0] * 16), round(centre[1] * 16)),
                (round(major * EXPLAINED_SCALE * 16), round(minor * EXPLAINED_SCALE * 16)),
                outline.angle_deg,
                0,
                360,
                1,
                -1,
                cv2.LINE_8,
                4,
            )
        uncovered = (covered == 0) & strict
        height, width = strict.shape
        kept = []
        for fit in found:
            centre = fit[0]
            major, _ = self.outline(centre / self.px_per_mm).semi_axes_px
            reach = math.ceil(major * UNEXPLAINED_REACH)
            x, y = round(centre[0]), round(centre[1])
            top, left = max(y - reach, 0), max(x - reach, 0)
            window = (
                slice(top, min(y + reach + 1, height)),
                slice(left, min(x + reach + 1, width)),
            )
            local_blobs = blobs[window]
            ys, xs = np.mgrid[window]
            near = (xs - centre[0]) ** 2 + (ys - centre[1]) ** 2 <= reach**2
            own = set(np.unique(local_blobs[near & (covered[window] > 0) & strict[window]]))
            own.discard(0)
            leftover = near & uncovered[window] & np.isin(local_blobs, list(own))
            if leftover.sum() <= MAX_UNEXPLAINED * ball_area:
                kept.append(fit)
        return kept

    def _validate(
        self, labels: _Labels, found: list[tuple[FloatArray, float, float]]
    ) -> list[tuple[FloatArray, float, float]]:
        """Drop the worst ball while any fails the final ring test, re-scoring the rest.

        Candidates on an arm or the cue can only pass acceptance by hiding each other's
        rings; once the worst is dropped, the others are exposed and fail in turn.
        """
        while found:
            worst = min(range(len(found)), key=lambda index: found[index][2])
            if found[worst][2] >= MIN_RING_CLOTH:
                break
            found = self._refit(labels, found[:worst] + found[worst + 1 :])
        return found

    def _candidates(self, mask: NDArray[np.bool_]) -> list[FloatArray]:
        distance = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5)
        peaks = (distance >= CANDIDATE_DEPTH * BALL_RADIUS_MM * self.px_per_mm) & (
            distance == cv2.dilate(distance, np.ones((5, 5), dtype=np.uint8))
        )
        points = np.argwhere(peaks)
        order = np.argsort(-distance[peaks])
        merge = CANDIDATE_MERGE * BALL_RADIUS_MM * self.px_per_mm
        kept: list[FloatArray] = []
        for row, column in points[order]:
            point = np.array([column, row], dtype=np.float64)
            if all(float(np.hypot(*(point - other))) > merge for other in kept):
                kept.append(point)
        return kept

    def _accept(
        self, labels: _Labels, pending: list[FloatArray]
    ) -> list[tuple[FloatArray, float, float]]:
        """Accept candidates best first, re-scoring the rest with accepted balls known."""
        accepted: list[tuple[FloatArray, float, float]] = []
        while pending:
            known = self._with_known(labels, accepted)
            scored = [
                fit
                for fit in (self._fit(known, centre) for centre in pending)
                if self._separate(fit[0], accepted)
            ]
            good = sorted(
                (
                    fit
                    for fit in scored
                    if fit[1] >= MIN_FILL
                    and fit[2] >= MIN_RING_CLOTH_CANDIDATE
                    and self._on_bed(fit[0])
                ),
                key=lambda fit: -(fit[1] + fit[2]),
            )
            added = False
            for fit in good:
                if self._separate(fit[0], accepted):
                    accepted.append(fit)
                    added = True
            if not added:
                break
            pending = [fit[0] for fit in scored if self._separate(fit[0], accepted)]
            # Balls hidden in a blob with their neighbours show up once those are known.
            residual = self._with_known(labels, accepted).generous[PAD_PX:-PAD_PX, PAD_PX:-PAD_PX]
            merge = CANDIDATE_MERGE * BALL_RADIUS_MM * self.px_per_mm
            pending += [
                point
                for point in self._candidates(residual == _FOREGROUND)
                if self._separate(point, accepted)
                and all(float(np.hypot(*(point - other))) > merge for other in pending)
            ]
        return accepted

    def _on_bed(self, centre: FloatArray) -> bool:
        margin = MIN_EDGE_DISTANCE * self.px_per_mm
        width, height = self.view_size
        return bool(
            margin <= centre[0] <= width - margin and margin <= centre[1] <= height - margin
        )

    def _separate(
        self, centre: FloatArray, accepted: list[tuple[FloatArray, float, float]]
    ) -> bool:
        limit = MIN_SEPARATION * self.px_per_mm
        return all(float(np.hypot(*(centre - other[0]))) > limit for other in accepted)

    def _with_known(
        self,
        labels: _Labels,
        balls: list[tuple[FloatArray, float, float]],
        skip: int | None = None,
    ) -> _Labels:
        """Labels with the outlines of known balls marked as neither foreground nor cloth."""
        known = _Labels(
            generous=labels.generous.copy(), strict=labels.strict.copy(), ring=labels.ring.copy()
        )
        for index, (centre, _, _) in enumerate(balls):
            if index == skip:
                continue
            outline = self.outline(centre / self.px_per_mm)
            major, minor = outline.semi_axes_px
            for layer in (known.generous, known.strict, known.ring):
                cv2.ellipse(
                    layer,
                    (round((centre[0] + PAD_PX) * 16), round((centre[1] + PAD_PX) * 16)),
                    (round(major * KNOWN_SCALE * 16), round(minor * KNOWN_SCALE * 16)),
                    outline.angle_deg,
                    0,
                    360,
                    _KNOWN,
                    -1,
                    cv2.LINE_8,
                    4,
                )
        return known

    def _fit(self, labels: _Labels, start: FloatArray) -> tuple[FloatArray, float, float]:
        """Move a candidate to its best-fitting position; return it with fill and ring scores."""
        outline = self.outline(start / self.px_per_mm)
        half, reach = outline.half, outline.half + SEARCH_PX
        x, y = round(start[0]) + PAD_PX, round(start[1]) + PAD_PX
        window = (slice(y - reach, y + reach + 1), slice(x - reach, x + reach + 1))
        scores = np.asarray(
            cv2.matchTemplate(labels.ring[window], outline.inside.astype(np.float32), cv2.TM_CCORR)
            - cv2.matchTemplate(labels.ring[window], outline.ring.astype(np.float32), cv2.TM_CCORR)
            - cv2.matchTemplate(
                labels.strict[window], outline.near_ring.astype(np.float32), cv2.TM_CCORR
            ),
            dtype=np.float64,
        )
        row, column = np.unravel_index(int(np.argmax(scores)), scores.shape)
        dx = _parabola_peak(scores[row, :], int(column))
        dy = _parabola_peak(scores[:, column], int(row))
        centre = np.array(
            [round(start[0]) + column - SEARCH_PX + dx, round(start[1]) + row - SEARCH_PX + dy]
        )
        top, left = y - reach + int(row), x - reach + int(column)
        size = 2 * half + 1
        patch = (slice(top, top + size), slice(left, left + size))
        fill = _share(labels.ring[patch][outline.inside], _FOREGROUND)
        ring = np.concatenate(
            [labels.ring[patch][outline.ring], labels.strict[patch][outline.near_ring]]
        )
        return centre, fill, _share(ring, _CLOTH)

    def _classify(self, view: Image, found: list[tuple[FloatArray, float, float]]) -> list[Ball]:
        hsv = np.asarray(cv2.cvtColor(view, cv2.COLOR_BGR2HSV), dtype=np.uint8)
        whiteness = [self._white_share(hsv, centre) for centre, _, _ in found]
        cue = int(np.argmax(whiteness)) if whiteness and max(whiteness) >= CUE_MIN_WHITE else -1
        return [
            Ball(
                position_mm=centre / self.px_per_mm,
                is_cue=index == cue,
                fill=fill,
                ring_cloth=ring,
            )
            for index, (centre, fill, ring) in enumerate(found)
        ]

    def _white_share(self, hsv: Image, centre: FloatArray) -> float:
        outline = self.outline(centre / self.px_per_mm)
        half = outline.half
        padded = np.pad(hsv, ((half, half), (half, half), (0, 0)))
        x, y = round(centre[0]) + half, round(centre[1]) + half
        patch = padded[y - half : y + half + 1, x - half : x + half + 1]
        pixels = patch[outline.cue_area]
        white = (pixels[:, 1] < CUE_MAX_SATURATION) & (pixels[:, 2] > CUE_MIN_VALUE)
        return float(white.mean()) if len(pixels) else 0.0


def ball_plane_homography(calibration: Calibration, px_per_mm: float = PX_PER_MM) -> FloatArray:
    """Homography from ball-plane view pixels to camera pixels.

    The plane lies one ball radius above the cloth, on the camera's side. Lens
    distortion is not modelled, as for the cloth-plane warp (ADR-0004).
    """
    pose = calibration.pose
    rotation, translation = pose.rotation, pose.tvec
    height = math.copysign(BALL_RADIUS_MM, float(pose.camera_centre[2]))
    plane_to_frame = calibration.intrinsics.camera_matrix @ np.column_stack(
        [rotation[:, 0], rotation[:, 1], rotation[:, 2] * height + translation]
    )
    view_to_plane = np.diag([1 / px_per_mm, 1 / px_per_mm, 1.0])
    return np.asarray(plane_to_frame @ view_to_plane, dtype=np.float64)


def silhouette(
    position_mm: FloatArray, nadir_mm: FloatArray, height_mm: float
) -> tuple[float, float, FloatArray]:
    """Semi-minor and semi-major axes (mm) and long-axis direction of a ball's outline.

    Seen along rays at angle t from the vertical, a sphere's outline on the plane
    through its centre is an ellipse with semi-axes R and R / cos(t), its long axis
    pointing away from the point below the camera (``nadir_mm``).
    """
    offset = np.asarray(position_mm, dtype=np.float64) - nadir_mm
    distance = float(np.hypot(*offset))
    cos_t = height_mm / math.hypot(distance, height_mm)
    direction = offset / distance if distance > 0 else np.array([1.0, 0.0])
    return BALL_RADIUS_MM, BALL_RADIUS_MM / cos_t, np.asarray(direction, dtype=np.float64)


def foreground_masks(
    view: Image, valid: NDArray[np.bool_], bed: NDArray[np.bool_] | None = None
) -> tuple[NDArray[np.bool_], NDArray[np.bool_]]:
    """Pixels of the ball-plane view that are not cloth: generous and strict.

    The generous mask also catches dark balls whose colour is close to the cloth, but
    includes some shadow; the strict mask leaves shadows out, but misses parts of dark
    balls. The local cloth colour is estimated from ``bed`` pixels only (default:
    ``valid``), so the cushion face or rail seen past the bed does not tint it.
    """
    on_bed = valid if bed is None else bed
    cloth = _cloth_estimate(view, on_bed)
    pixels = view.astype(np.float32)
    cloth_float = cloth.astype(np.float32)
    total = pixels.sum(axis=2, keepdims=True) + 1
    cloth_total = cloth_float.sum(axis=2, keepdims=True) + 1
    chroma = np.linalg.norm(pixels / total - cloth_float / cloth_total, axis=2) * 255
    ratio = (total / cloth_total)[..., 0]
    lab = cv2.cvtColor(view, cv2.COLOR_BGR2LAB).astype(np.float32)
    cloth_lab = cv2.cvtColor(cloth, cv2.COLOR_BGR2LAB).astype(np.float32)
    difference = lab - cloth_lab
    lab_chroma = np.hypot(difference[..., 1], difference[..., 2])
    strict = ((chroma > CHROMA_THRESHOLD) | (ratio > BRIGHT_RATIO) | (ratio < DARK_RATIO)) & valid
    generous = strict | (
        (
            (lab_chroma > LAB_CHROMA_THRESHOLD)
            | (difference[..., 0] > LAB_BRIGHTER)
            | (difference[..., 0] < LAB_DARKER)
        )
        & valid
    )
    return _clean(generous), _clean(strict)


def _chromaticity(pixels: NDArray[np.float32]) -> NDArray[np.float32]:
    return np.asarray(pixels / (pixels.sum(axis=-1, keepdims=True) + 1), dtype=np.float32)


def _cloth_estimate(view: Image, bed: NDArray[np.bool_]) -> Image:
    """Local cloth colour: a smoothed average of the bed pixels that have cloth's colour.

    A weighted (normalised) blur over pixels close to the bed's median chromaticity,
    so large non-cloth objects such as an arm do not become "cloth".
    """
    height, width = view.shape[:2]
    pixels = view.astype(np.float32)
    if not bed.any():
        return view.copy()
    reference = np.median(_chromaticity(pixels[bed]), axis=0)
    distance = np.linalg.norm(_chromaticity(pixels) - reference, axis=-1) * 255
    weight = (bed & (distance < CLOTH_CHROMA_LIMIT)).astype(np.float32)
    size = (max(1, round(width * CLOTH_SCALE)), max(1, round(height * CLOTH_SCALE)))
    small_weight = cv2.resize(weight, size, interpolation=cv2.INTER_AREA)
    small_sum = cv2.resize(pixels * weight[..., None], size, interpolation=cv2.INTER_AREA)
    blurred_weight = cv2.GaussianBlur(small_weight, (0, 0), CLOTH_SIGMA)
    blurred_sum = cv2.GaussianBlur(small_sum, (0, 0), CLOTH_SIGMA)
    fallback = np.median(pixels[weight > 0] if weight.any() else pixels[bed], axis=0)
    small_cloth = np.where(
        blurred_weight[..., None] > MIN_CLOTH_WEIGHT,
        blurred_sum / np.maximum(blurred_weight[..., None], MIN_CLOTH_WEIGHT),
        fallback,
    )
    cloth = cv2.resize(
        small_cloth.astype(np.float32), (width, height), interpolation=cv2.INTER_LINEAR
    )
    return np.asarray(np.clip(cloth, 0, 255), dtype=np.uint8)


def _clean(mask: NDArray[np.bool_]) -> NDArray[np.bool_]:
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    cleaned = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, kernel)
    cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, kernel)
    return np.asarray(cleaned, dtype=bool)


def _scores(mask: NDArray[np.bool_], unknown: NDArray[np.bool_]) -> NDArray[np.float32]:
    """Padded per-pixel scores: +1 where the mask is set, -1 elsewhere, 0 where unknown."""
    scores = np.where(mask, _FOREGROUND, _CLOTH).astype(np.float32)
    scores[unknown] = _KNOWN
    return np.pad(scores, PAD_PX, constant_values=_KNOWN)


def _share(values: NDArray[np.float32], label: float) -> float:
    """Share of the values with ``label`` among those that are not known balls."""
    counted = values[values != _KNOWN]
    return float((counted == label).mean()) if len(counted) else 0.0


def _parabola_peak(values: NDArray[np.float64], index: int) -> float:
    """Sub-sample offset of a peak from a parabola through it and its neighbours."""
    if index <= 0 or index >= len(values) - 1:
        return 0.0
    left, centre, right = values[index - 1], values[index], values[index + 1]
    curvature = left - 2 * centre + right
    if curvature >= 0:
        return 0.0
    return float(0.5 * (left - right) / curvature)
