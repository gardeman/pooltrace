<script lang="ts">
import type { AppState } from "../lib/app.svelte";
import type { Clip, Job, LabelsEntry } from "../lib/types";

let { app, tab = null }: { app: AppState; tab?: string | null } = $props();
let current = $derived(tab === "replay" || tab === "measure" ? tab : "clips");
let clips = $state<Clip[]>([]);
let labels = $state<LabelsEntry[]>([]);
let chosen = $state<string[]>([]);
let labelFile = $state("");
let calibration = $state("");
let out = $state("profiles/measured.toml");
let message = $state("");

$effect(() => {
  void (async () => {
    try {
      [clips, labels] = await Promise.all([
        app.api.get<Clip[]>("/api/clips"),
        app.api.get<LabelsEntry[]>("/api/labels"),
      ]);
      labelFile ||= labels[0]?.file ?? "";
    } catch (problem) {
      message = problem instanceof Error ? problem.message : String(problem);
    }
  })();
});

async function start(path: string, body: Record<string, unknown>): Promise<void> {
  try {
    const job = await app.api.post<Job>(path, body);
    await app.poll();
    location.hash = `#/jobs/${job.id}`;
  } catch (problem) {
    message = problem instanceof Error ? problem.message : String(problem);
  }
}

const toggle = (path: string) =>
  (chosen = chosen.includes(path) ? chosen.filter((item) => item !== path) : [...chosen, path]);
</script>

<main class="page" data-testid="review">
  <h1>Review</h1>
  <nav class="tabs" aria-label="Review">
    <a href="#/review/clips" class:active={current === "clips"}>Clips</a>
    <a href="#/review/replay" class:active={current === "replay"}>Replay</a>
    <a href="#/review/measure" class:active={current === "measure"}>Measure table</a>
  </nav>

  {#if current === "clips"}
    <ul class="list" data-testid="clips">
      {#each clips as clip (clip.path)}
        <li>
          <span>{clip.path} <span class="muted">{clip.frames} frames</span></span>
          <button type="button" onclick={async () => {
            await app.api.put("/api/source", { video: clip.path, loop: true });
            location.hash = "#/play";
          }}>Play</button>
        </li>
      {:else}
        <li class="muted">No clips in the data directory. <a href="#/play">Record one on Play</a>, or copy clips into it.</li>
      {/each}
    </ul>
  {:else}
    <fieldset>
      <legend>Clips</legend>
      {#each clips as clip (clip.path)}
        <label class="check"><input type="checkbox" checked={chosen.includes(clip.path)} onchange={() => toggle(clip.path)} /> {clip.path}</label>
      {:else}
        <p class="muted">No clips in the data directory. <a href="#/play">Record one on Play</a>, or copy clips into it.</p>
      {/each}
    </fieldset>
    <label>Calibration (optional; default: from each clip's first frame)
      <input bind:value={calibration} placeholder="calibration.json" />
    </label>
    {#if current === "replay"}
      <label>Labels
        <select bind:value={labelFile} data-testid="labels">
          {#each labels as entry (entry.file)}<option value={entry.file}>{entry.file} ({entry.shots} shots)</option>{/each}
        </select>
      </label>
      <button type="button" disabled={!chosen.length || !labelFile} data-testid="start-replay" onclick={() =>
        start("/api/jobs/replay", { clips: chosen, labels: labelFile, ...(calibration ? { calibration } : {}) })}>Start replay</button>
    {:else}
      <p class="muted">
        Measure from clips of single balls hit in the centre, without spin, rolling to a stop
        and bouncing off cushions.
        <a href="https://gardeman.github.io/pooltrace/usage/#recording-clips-for-measuring-a-table" target="_blank" rel="noreferrer">How to record them</a>
      </p>
      <label>Profile to write <input bind:value={out} /></label>
      <button type="button" disabled={!chosen.length || !out} data-testid="start-measure" onclick={() =>
        start("/api/jobs/measure-table", { clips: chosen, out, ...(calibration ? { calibration } : {}) })}>Start measuring</button>
    {/if}
  {/if}
  {#if message}<p class="bad-text" role="alert">{message}</p>{/if}
</main>

<style>
  .tabs {
    display: flex;
    gap: 8px;
    margin-bottom: 12px;
  }
  .tabs a {
    padding: 10px 12px;
    border-radius: 6px;
    background: var(--panel);
    color: var(--text);
    text-decoration: none;
  }
  .tabs a.active {
    background: var(--accent);
    color: var(--bg);
  }
  .list {
    list-style: none;
    padding: 0;
    display: grid;
    gap: 6px;
  }
  .list li {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }
  fieldset {
    border: 1px solid var(--line);
    display: grid;
    gap: 4px;
    margin-bottom: 8px;
  }
  .check {
    display: flex;
    gap: 8px;
    align-items: center;
    min-height: 40px;
  }
  label {
    display: grid;
    gap: 4px;
    margin: 8px 0;
  }
  .bad-text {
    color: var(--bad);
  }
</style>
