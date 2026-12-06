<script lang="ts">
// The live snapshot drawn on a canvas, over the camera image or on a top-down table.
import { render, shapesFor } from "../lib/draw";
import { cameraView, topDownView, type View } from "../lib/projection";
import type { Point, Projection, StateMessage } from "../lib/types";

let {
  snapshot,
  projection,
  mode,
  videoUrl = "",
  onaim,
  onclear,
}: {
  snapshot: StateMessage | null;
  projection: Projection | null;
  mode: "camera" | "top";
  videoUrl?: string;
  onaim?: (point: Point) => void;
  onclear?: () => void;
} = $props();

let canvas: HTMLCanvasElement | undefined = $state();
let box: HTMLDivElement | undefined = $state();
let width = $state(0);
let height = $state(0);

let aspect = $derived.by(() => {
  if (mode === "camera" && projection) return projection.image_size[0] / projection.image_size[1];
  if (projection) return projection.table_mm[0] / projection.table_mm[1];
  return 16 / 9;
});

function view(): View | null {
  if (!projection || width === 0) return null;
  return mode === "camera"
    ? cameraView(projection.homography, projection.image_size, [width, height])
    : topDownView(projection.table_mm, [width, height]);
}

$effect(() => {
  if (!canvas) return;
  const context = canvas.getContext("2d");
  if (!context) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.clearRect(0, 0, width, height);
  const mapping = view();
  if (mode === "top" && mapping && projection) {
    const [x0, y0] = mapping.toScreen([0, 0]);
    const [x1, y1] = mapping.toScreen(projection.table_mm);
    context.fillStyle = "#1f5c3a";
    context.fillRect(x0, y0, x1 - x0, y1 - y0);
  }
  if (snapshot && mapping) render(context, shapesFor(snapshot, mapping));
});

function point(event: MouseEvent): Point | null {
  const mapping = view();
  if (!mapping || !box) return null;
  const rect = box.getBoundingClientRect();
  return mapping.toTable([event.clientX - rect.left, event.clientY - rect.top]);
}

function click(event: MouseEvent): void {
  const target = point(event);
  if (target && onaim) onaim(target);
}

function clear(event: MouseEvent): void {
  event.preventDefault();
  onclear?.();
}
</script>

<div
  class="live {mode}"
  bind:this={box}
  bind:clientWidth={width}
  bind:clientHeight={height}
  style="aspect-ratio: {aspect}"
  data-testid="live-{mode}"
>
  {#if mode === "camera" && videoUrl}
    <img src={videoUrl} alt="Live camera" />
  {/if}
  <canvas
    bind:this={canvas}
    style="width: {width}px; height: {height}px"
    onclick={click}
    oncontextmenu={clear}
    data-testid="canvas-{mode}"
    aria-label={mode === "camera" ? "Camera view: click to aim" : "Top-down table: click to aim"}
  ></canvas>
</div>

<style>
  .live {
    position: relative;
    width: 100%;
    background: #000;
    overflow: hidden;
  }
  .live.top {
    background: var(--panel);
  }
  img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: fill;
  }
  canvas {
    position: absolute;
    inset: 0;
    cursor: crosshair;
    touch-action: manipulation;
  }
</style>
