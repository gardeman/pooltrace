<script lang="ts">
import LiveCanvas from "../components/LiveCanvas.svelte";
import ShotPanel from "../components/ShotPanel.svelte";
import type { AppState } from "../lib/app.svelte";
import type { Point } from "../lib/types";

let { app }: { app: AppState } = $props();
let view = $state<"camera" | "top" | "both">("camera");
let message = $state("");
let snapshot = $derived(
  app.live.stale && app.live.state ? { ...app.live.state, prediction: null } : app.live.state,
);
let recording = $derived(app.status?.recording ?? null);

async function aim(point: Point): Promise<void> {
  await act(() => app.api.put("/api/aim", { point_mm: point }));
}

async function act(request: () => Promise<unknown>): Promise<void> {
  try {
    await request();
    message = "";
    await app.poll();
  } catch (problem) {
    message = problem instanceof Error ? problem.message : String(problem);
  }
}
</script>

<div class="play" data-testid="play">
  <div class="views {view}">
    {#if view !== "top"}
      <LiveCanvas
        {snapshot}
        projection={app.projection}
        mode="camera"
        videoUrl={app.api.url("/stream/raw.mjpg", { width: 1280 })}
        onaim={aim}
        onclear={() => act(() => app.api.delete("/api/aim"))}
      />
    {/if}
    {#if view !== "camera"}
      <LiveCanvas {snapshot} projection={app.projection} mode="top" onaim={aim} onclear={() => act(() => app.api.delete("/api/aim"))} />
    {/if}
    {#if app.live.stale}<div class="stale" data-testid="stale">stale</div>{/if}
  </div>
  <p class="summary" data-testid="summary">{snapshot?.summary ?? (app.projection ? "" : "Not calibrated")}</p>
  <div class="bar">
    <div class="segmented" role="group" aria-label="View">
      {#each [["camera", "Camera"], ["top", "Top-down"], ["both", "Both"]] as [value, label] (value)}
        <button type="button" aria-pressed={view === value} onclick={() => (view = value as typeof view)}>{label}</button>
      {/each}
    </div>
    <button type="button" onclick={() => act(() => app.api.delete("/api/aim"))}>Clear aim</button>
    {#if recording}
      <button type="button" class="danger" data-testid="record" onclick={() => act(() => app.api.delete("/api/recording"))}>Stop recording</button>
    {:else}
      <button type="button" data-testid="record" onclick={() => act(() => app.api.post("/api/recording", {}))}>Record</button>
    {/if}
  </div>
  {#if message}<p class="error" role="alert">{message}</p>{/if}
  <ShotPanel {app} />
</div>

<style>
  .play {
    display: grid;
    gap: 4px;
  }
  .views {
    position: relative;
    display: grid;
    gap: 8px;
  }
  @media (min-width: 1024px) {
    .views.both {
      grid-template-columns: 2fr 1fr;
      align-items: start;
    }
  }
  .stale {
    position: absolute;
    top: 8px;
    right: 8px;
    background: var(--bad);
    color: #fff;
    padding: 2px 10px;
    border-radius: 4px;
    font-weight: 600;
  }
  .summary {
    padding: 4px 12px;
    font-weight: 600;
    min-height: 1.4em;
  }
  .bar {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding: 0 12px;
  }
  .segmented {
    display: inline-flex;
  }
  .segmented button[aria-pressed="true"] {
    background: var(--accent);
    color: var(--bg);
  }
  .error {
    color: var(--bad);
    padding: 0 12px;
  }
</style>
