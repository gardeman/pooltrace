// Table millimetres to image pixels and back, through the ball-plane homography of
// GET /api/calibration/projection (ADR-0013).
import type { Point } from "./types";

export type Matrix = number[][];

export const BALL_RADIUS_MM = 57.15 / 2;

export function apply(matrix: Matrix, [x, y]: Point): Point {
  const w = matrix[2][0] * x + matrix[2][1] * y + matrix[2][2];
  return [
    (matrix[0][0] * x + matrix[0][1] * y + matrix[0][2]) / w,
    (matrix[1][0] * x + matrix[1][1] * y + matrix[1][2]) / w,
  ];
}

export function invert(m: Matrix): Matrix {
  const [a, b, c] = m[0];
  const [d, e, f] = m[1];
  const [g, h, i] = m[2];
  const A = e * i - f * h;
  const B = -(d * i - f * g);
  const C = d * h - e * g;
  const det = a * A + b * B + c * C;
  if (Math.abs(det) < 1e-12) throw new Error("the projection cannot be inverted");
  return [
    [A / det, -(b * i - c * h) / det, (b * f - c * e) / det],
    [B / det, (a * i - c * g) / det, -(a * f - c * d) / det],
    [C / det, -(a * h - b * g) / det, (a * e - b * d) / det],
  ];
}

/** Maps table millimetres onto a canvas showing the camera image at another size. */
export interface View {
  toScreen(point: Point): Point;
  toTable(point: Point): Point;
  radius(point: Point): number;
}

export function cameraView(
  matrix: Matrix,
  image: [number, number],
  canvas: [number, number],
): View {
  const sx = canvas[0] / image[0];
  const sy = canvas[1] / image[1];
  const inverse = invert(matrix);
  const toScreen = (point: Point): Point => {
    const [u, v] = apply(matrix, point);
    return [u * sx, v * sy];
  };
  return {
    toScreen,
    toTable: ([x, y]) => apply(inverse, [x / sx, y / sy]),
    radius: (point) => {
      const [x0, y0] = toScreen(point);
      const [x1, y1] = toScreen([point[0] + BALL_RADIUS_MM, point[1]]);
      return Math.hypot(x1 - x0, y1 - y0);
    },
  };
}

/** The table seen from above, fitted into the canvas with a margin. */
export function topDownView(table: [number, number], canvas: [number, number], margin = 12): View {
  const scale = Math.min((canvas[0] - 2 * margin) / table[0], (canvas[1] - 2 * margin) / table[1]);
  const left = (canvas[0] - table[0] * scale) / 2;
  const top = (canvas[1] - table[1] * scale) / 2;
  return {
    toScreen: ([x, y]) => [left + x * scale, top + y * scale],
    toTable: ([x, y]) => [(x - left) / scale, (y - top) / scale],
    radius: () => BALL_RADIUS_MM * scale,
  };
}
