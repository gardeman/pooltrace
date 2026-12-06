import { describe, expect, it } from "vitest";
import { COLOURS, shapesFor } from "./draw";
import { stateMessage } from "./fixtures";
import { topDownView } from "./projection";

const view = topDownView([1980, 990], [1980, 990], 0);

describe("shapesFor", () => {
  it("draws the paths, ghost ball, stop ring, pot, balls and aim point", () => {
    const shapes = shapesFor(stateMessage(), view);
    const kinds = shapes.map((shape) => shape.kind);
    expect(kinds.filter((kind) => kind === "path")).toHaveLength(2);
    const rings = shapes.filter((shape) => shape.kind === "ring");
    expect(rings.some((ring) => ring.kind === "ring" && ring.width === 3)).toBe(true);
    expect(rings.filter((ring) => ring.kind === "ring" && ring.width === 2)).toHaveLength(2);
    const pot = shapes.find((shape) => shape.kind === "disc" && shape.radius > 5);
    expect(pot?.colour).toBe(COLOURS.uncertain);
    expect(shapes.some((shape) => shape.kind === "disc" && shape.colour === COLOURS.aim)).toBe(
      true,
    );
    const [cuePath] = shapes;
    expect(cuePath.kind === "path" && cuePath.colour).toBe(COLOURS.cue);
  });

  it("dims the prediction while the aim is not locked", () => {
    const state = stateMessage();
    if (state.prediction) state.prediction.dimmed = true;
    const paths = shapesFor(state, view).filter((shape) => shape.kind === "path");
    expect(paths.every((shape) => shape.alpha < 1)).toBe(true);
  });

  it("hides the prediction during a shot but keeps the balls", () => {
    const shapes = shapesFor(stateMessage({ phase: "shot" }), view);
    expect(shapes.some((shape) => shape.kind === "path")).toBe(false);
    expect(shapes.filter((shape) => shape.kind === "ring")).toHaveLength(2);
  });

  it("marks a miss with a cross", () => {
    const state = stateMessage();
    if (state.prediction) {
      state.prediction.events = [
        { kind: "miss", ball: 1, position_mm: [1500, 495], other: null, confidence: 1 },
      ];
    }
    expect(shapesFor(state, view).some((shape) => shape.kind === "cross")).toBe(true);
  });
});
