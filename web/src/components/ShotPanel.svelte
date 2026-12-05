<script lang="ts">
import type { AppState } from "../lib/app.svelte";
import { SPEED_PRESETS, type Tip } from "../lib/tip";
import TipPicker from "./TipPicker.svelte";

let { app }: { app: AppState } = $props();
let settings = $derived(app.live.state?.settings ?? app.status?.settings ?? null);
let pending: ReturnType<typeof setTimeout> | null = null;
let error = $state("");

let changes: Record<string, unknown> = {};

/** Queue a settings change; changes within 120 ms are sent together, none lost. */
function send(change: Record<string, unknown>): void {
  changes = { ...changes, ...change };
  if (pending) clearTimeout(pending);
  pending = setTimeout(async () => {
    const batch = changes;
    changes = {};
    try {
      await app.api.put("/api/settings", batch);
      error = "";
    } catch (problem) {
      error = problem instanceof Error ? problem.message : String(problem);
    }
  }, 120);
}

function setTip(tip: Tip): void {
  send({ follow: tip.follow, side: tip.side });
}
</script>

<section class="shot" aria-label="Shot settings" data-testid="shot-panel">
  {#if settings}
    <label class="speed">
      <span>Speed <strong data-testid="speed-value">{(settings.speed_mm_s / 1000).toFixed(2)} m/s</strong></span>
      <input
        type="range"
        min="500"
        max="6000"
        step="100"
        value={settings.speed_mm_s}
        data-testid="speed"
        oninput={(event) => send({ speed_mm_s: Number((event.currentTarget as HTMLInputElement).value) })}
      />
    </label>
    <div class="presets">
      {#each SPEED_PRESETS as preset (preset.name)}
        <button type="button" onclick={() => send({ speed_mm_s: preset.speed_mm_s })}>{preset.name}</button>
      {/each}
    </div>
    <TipPicker tip={{ follow: settings.follow, side: settings.side }} onchange={setTip} />
    <div class="row">
      <button type="button" onclick={() => send({ follow: 0, side: 0 })}>Centre hit</button>
      <label>
        Model
        <select value={settings.model} onchange={(event) => send({ model: (event.currentTarget as HTMLSelectElement).value })} data-testid="model">
          <option value="physical">physical</option>
          <option value="geometric">geometric</option>
        </select>
      </label>
    </div>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
  {:else}
    <p class="muted">Waiting for the server…</p>
  {/if}
</section>

<style>
  .shot {
    display: grid;
    gap: 10px;
    padding: 12px;
  }
  .speed {
    display: grid;
    gap: 4px;
  }
  input[type="range"] {
    width: 100%;
    min-height: 36px;
  }
  .presets,
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }
  .error {
    color: var(--bad);
  }
</style>
