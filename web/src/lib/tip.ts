// The cue-ball tip picker: a point on the drawn ball and the cue-tip offset it means.
// Up is follow, down is draw, right is right side; the offset is in ball radii, at most
// MAX_OFFSET from the centre like the API allows (ADR-0009).

export const MAX_OFFSET = 0.5;
export const STEP = 0.05;

export interface Tip {
  follow: number;
  side: number;
}

/** The tip offset for a point on a ball drawn at centre (cx, cy) with radius r pixels;
 * the whole drawn ball spans offsets of ±MAX_OFFSET. */
export function tipFromPoint(x: number, y: number, cx: number, cy: number, r: number): Tip {
  let side = ((x - cx) / r) * MAX_OFFSET;
  let follow = ((cy - y) / r) * MAX_OFFSET;
  const length = Math.hypot(side, follow);
  if (length > MAX_OFFSET) {
    side = (side / length) * MAX_OFFSET;
    follow = (follow / length) * MAX_OFFSET;
  }
  let tip = { follow: snap(follow), side: snap(side) };
  // Snapping can push the tip just outside the disc: step the larger part back in.
  while (Math.hypot(tip.follow, tip.side) > MAX_OFFSET + 1e-9) {
    tip =
      Math.abs(tip.follow) >= Math.abs(tip.side)
        ? { ...tip, follow: snap(tip.follow - Math.sign(tip.follow) * STEP) }
        : { ...tip, side: snap(tip.side - Math.sign(tip.side) * STEP) };
  }
  return tip;
}

export function pointFromTip(tip: Tip, cx: number, cy: number, r: number): [number, number] {
  return [cx + (tip.side / MAX_OFFSET) * r, cy - (tip.follow / MAX_OFFSET) * r];
}

export function describeTip({ follow, side }: Tip): string {
  const parts = [];
  if (follow) parts.push(`${follow > 0 ? "follow" : "draw"} ${Math.abs(follow).toFixed(2)}`);
  if (side) parts.push(`${side > 0 ? "right" : "left"} ${Math.abs(side).toFixed(2)}`);
  return parts.join(", ") || "centre";
}

function snap(value: number): number {
  const snapped = Math.round(value / STEP) * STEP;
  const clamped = Math.max(-MAX_OFFSET, Math.min(MAX_OFFSET, snapped));
  return Object.is(clamped, -0) ? 0 : Number(clamped.toFixed(2));
}

export const SPEED_PRESETS = [
  { name: "soft", speed_mm_s: 1000 },
  { name: "medium", speed_mm_s: 2000 },
  { name: "firm", speed_mm_s: 3500 },
  { name: "break", speed_mm_s: 6000 },
] as const;
