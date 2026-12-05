<script lang="ts">
import type { AppState } from "../lib/app.svelte";

let { app }: { app: AppState } = $props();
let status = $derived(app.status);
const docs = "https://gardeman.github.io/pooltrace/";
const ms = (value: number | null | undefined) => (value == null ? "—" : `${value.toFixed(1)} ms`);
</script>

<main class="page" data-testid="status">
  <h1>Status</h1>
  {#if status}
    <dl>
      <dt>Connection</dt>
      <dd>{app.live.connected ? "connected" : "reconnecting"}{app.live.stale ? ", stale" : ""}</dd>
      <dt>Engine</dt>
      <dd data-testid="engine-state">{status.state}{status.error ? `: ${status.error}` : ""}</dd>
      <dt>Source</dt>
      <dd>{status.source.video ? `clip ${status.source.video}${status.source.loop ? " (loop)" : ""}` : `webcam ${status.source.camera}`} · {status.source_fps} fps</dd>
      <dt>Calibration</dt>
      <dd>{status.calibrated ? `${status.calibration_file} (${status.table})` : "not calibrated"}</dd>
      <dt>Drift check</dt>
      <dd>{status.drift || "—"}</dd>
      <dt>Shot settings</dt>
      <dd>{status.settings.model} · {status.shot_settings} · cue elevation {status.settings.cue_elevation_deg}° · profile {status.settings.profile ?? "default"}</dd>
      <dt>Time per frame</dt>
      <dd data-testid="timing">{ms(status.timing.frame_ms_median)} median, {ms(status.timing.frame_ms_p95)} p95 · {status.timing.processed_fps} fps</dd>
      <dt>Capture to state</dt>
      <dd>{ms(status.timing.latency_ms_median)} median, {ms(status.timing.latency_ms_p95)} p95</dd>
    </dl>
  {:else if app.error}
    <p class="error">{app.error}</p>
  {:else}
    <p class="muted">Loading…</p>
  {/if}
  <p><a href="#/connect" data-testid="change-token">Connect with another token</a></p>
  <h2>Documentation</h2>
  <ul>
    <li><a href={docs} target="_blank" rel="noreferrer">pooltrace documentation</a></li>
    <li><a href="{docs}web-app/" target="_blank" rel="noreferrer">Web app guide</a></li>
    <li><a href="{docs}reference/http-api/" target="_blank" rel="noreferrer">HTTP API reference</a></li>
  </ul>
</main>

<style>
  dl {
    display: grid;
    grid-template-columns: max-content 1fr;
    gap: 6px 16px;
  }
  dt {
    color: var(--muted);
  }
  dd {
    margin: 0;
    overflow-wrap: anywhere;
  }
  .error {
    color: var(--bad);
  }
</style>
