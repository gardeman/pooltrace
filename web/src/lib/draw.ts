// What to draw for one state message, as plain shapes (testable), and drawing them on a
// canvas. Colours follow the pooltrace run overlay (ADR-0006, ADR-0009).
import type { View } from "./projection";
import type { Point, StateMessage } from "./types";

export const COLOURS = {
  cue: "#ffffff",
  object: "#00e5ff",
  ball: "#ff4dff",
  aim: "#ffd400",
  pocket: "#7dff8a",
  miss: "#ff4d4d",
  uncertain: "#ffa500",
};

export type Shape =
  | { kind: "path"; points: Point[]; colour: string; width: number; alpha: number }
  | { kind: "ring"; centre: Point; radius: number; colour: string; width: number; alpha: number }
  | { kind: "disc"; centre: Point; radius: number; colour: string; alpha: number }
  | { kind: "cross"; centre: Point; size: number; colour: string; alpha: number };

/** The shapes for one state: balls always; the prediction unless a shot is in progress. */
export function shapesFor(state: StateMessage, view: View): Shape[] {
  const shapes: Shape[] = [];
  const prediction = state.phase === "shot" ? null : state.prediction;
  if (prediction) {
    const alpha = prediction.dimmed ? 0.45 : 1;
    for (const path of prediction.paths) {
      shapes.push({
        kind: "path",
        points: path.points_mm.map(view.toScreen),
        colour: path.cue ? COLOURS.cue : COLOURS.object,
        width: 2,
        alpha,
      });
    }
    if (prediction.ghost_mm) {
      shapes.push(ring(view, prediction.ghost_mm, COLOURS.cue, 1.5, alpha));
    }
    const cueBall = prediction.paths.find((path) => path.cue)?.ball;
    for (const event of prediction.events) {
      const colour = event.confidence < 0.75 ? COLOURS.uncertain : null;
      if (event.kind === "stop") {
        const base = event.ball === cueBall ? COLOURS.cue : COLOURS.object;
        shapes.push(ring(view, event.position_mm, colour ?? base, 3, alpha));
      } else if (event.kind === "pocket") {
        const [x, y] = view.toScreen(event.position_mm);
        shapes.push({
          kind: "disc",
          centre: [x, y],
          radius: view.radius(event.position_mm) * 1.4,
          colour: colour ?? COLOURS.pocket,
          alpha: 0.6 * alpha,
        });
      } else if (event.kind === "miss") {
        shapes.push({
          kind: "cross",
          centre: view.toScreen(event.position_mm),
          size: view.radius(event.position_mm),
          colour: COLOURS.miss,
          alpha,
        });
      }
    }
  }
  for (const ball of state.balls) {
    shapes.push(ring(view, ball.position_mm, ball.cue ? COLOURS.cue : COLOURS.ball, 2, 1));
  }
  if (state.aim_point_mm) {
    const [x, y] = view.toScreen(state.aim_point_mm);
    shapes.push({ kind: "disc", centre: [x, y], radius: 5, colour: COLOURS.aim, alpha: 1 });
  }
  return shapes;
}

function ring(view: View, centre: Point, colour: string, width: number, alpha: number): Shape {
  return {
    kind: "ring",
    centre: view.toScreen(centre),
    radius: view.radius(centre),
    colour,
    width,
    alpha,
  };
}

export function render(context: CanvasRenderingContext2D, shapes: Shape[]): void {
  for (const shape of shapes) {
    context.globalAlpha = shape.alpha;
    if (shape.kind === "path") {
      context.strokeStyle = shape.colour;
      context.lineWidth = shape.width;
      context.beginPath();
      shape.points.forEach(([x, y], index) => {
        if (index === 0) context.moveTo(x, y);
        else context.lineTo(x, y);
      });
      context.stroke();
    } else if (shape.kind === "ring") {
      context.strokeStyle = shape.colour;
      context.lineWidth = shape.width;
      context.beginPath();
      context.arc(shape.centre[0], shape.centre[1], shape.radius, 0, 2 * Math.PI);
      context.stroke();
    } else if (shape.kind === "disc") {
      context.fillStyle = shape.colour;
      context.beginPath();
      context.arc(shape.centre[0], shape.centre[1], shape.radius, 0, 2 * Math.PI);
      context.fill();
    } else {
      const [x, y] = shape.centre;
      context.strokeStyle = shape.colour;
      context.lineWidth = 3;
      context.beginPath();
      context.moveTo(x - shape.size, y - shape.size);
      context.lineTo(x + shape.size, y + shape.size);
      context.moveTo(x + shape.size, y - shape.size);
      context.lineTo(x - shape.size, y + shape.size);
      context.stroke();
    }
  }
  context.globalAlpha = 1;
}
