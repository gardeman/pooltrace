import { describe, expect, it } from "vitest";
import { apply, BALL_RADIUS_MM, cameraView, invert, topDownView } from "./projection";

const H = [
  [0.8, 0.1, 120],
  [0.05, 0.7, 60],
  [0.0001, 0.00005, 1],
];

describe("projection", () => {
  it("inverts the homography", () => {
    const back = apply(invert(H), apply(H, [600, 300]));
    expect(back[0]).toBeCloseTo(600, 6);
    expect(back[1]).toBeCloseTo(300, 6);
  });

  it("maps the camera view to a canvas of another size and back", () => {
    const view = cameraView(H, [1920, 1080], [960, 540]);
    const [x, y] = view.toScreen([600, 300]);
    const [u, v] = apply(H, [600, 300]);
    expect(x).toBeCloseTo(u / 2, 6);
    expect(y).toBeCloseTo(v / 2, 6);
    const [tx, ty] = view.toTable([x, y]);
    expect(tx).toBeCloseTo(600, 4);
    expect(ty).toBeCloseTo(300, 4);
    expect(view.radius([600, 300])).toBeGreaterThan(5);
  });

  it("fits the table into the top-down canvas", () => {
    const view = topDownView([1980, 990], [412, 220], 12);
    const [x0, y0] = view.toScreen([0, 0]);
    const [x1, y1] = view.toScreen([1980, 990]);
    expect(x0).toBeGreaterThanOrEqual(12);
    expect(x1).toBeLessThanOrEqual(400);
    expect(y1 - y0).toBeCloseTo((x1 - x0) / 2, 6);
    expect(view.radius([0, 0])).toBeCloseTo(BALL_RADIUS_MM * ((x1 - x0) / 1980), 6);
    const [x, y] = view.toTable(view.toScreen([500, 250]));
    expect(x).toBeCloseTo(500, 9);
    expect(y).toBeCloseTo(250, 9);
  });

  it("refuses a singular matrix", () => {
    expect(() =>
      invert([
        [1, 2, 3],
        [2, 4, 6],
        [0, 0, 1],
      ]),
    ).toThrow();
  });
});
