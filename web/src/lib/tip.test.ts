import { describe, expect, it } from "vitest";
import { describeTip, MAX_OFFSET, pointFromTip, tipFromPoint } from "./tip";

describe("tip picker", () => {
  it("maps up to follow, down to draw and right to right side", () => {
    expect(tipFromPoint(50, 0, 50, 50, 50)).toEqual({ follow: MAX_OFFSET, side: 0 });
    expect(tipFromPoint(50, 100, 50, 50, 50)).toEqual({ follow: -MAX_OFFSET, side: 0 });
    expect(tipFromPoint(75, 50, 50, 50, 50)).toEqual({ follow: 0, side: 0.25 });
  });

  it("keeps the tip within the allowed offset", () => {
    const tip = tipFromPoint(200, -200, 50, 50, 50);
    expect(Math.hypot(tip.follow, tip.side)).toBeLessThanOrEqual(MAX_OFFSET + 1e-9);
  });

  it("snaps to steps of 0.05 and round-trips through the marker", () => {
    const tip = tipFromPoint(61, 38, 50, 50, 50);
    expect(tip).toEqual({ follow: 0.1, side: 0.1 });
    const [x, y] = pointFromTip(tip, 50, 50, 50);
    expect(tipFromPoint(x, y, 50, 50, 50)).toEqual(tip);
  });

  it("describes the tip in words", () => {
    expect(describeTip({ follow: 0, side: 0 })).toBe("centre");
    expect(describeTip({ follow: -0.3, side: 0.1 })).toBe("draw 0.30, right 0.10");
  });
});
