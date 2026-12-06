<script lang="ts">
import type { AppState } from "../lib/app.svelte";

let { app }: { app: AppState } = $props();
let live = $derived(app.live);
let age = $derived(live.state ? Math.max(0, live.now - live.receivedAt) : null);
</script>

<a class="strip" href="#/status" data-testid="status-strip" class:bad={live.stale}>
  <span class="dot" class:ok={!live.stale}></span>
  {#if !live.connected}
    <span data-testid="connection">reconnecting</span>
  {:else if live.stale}
    <span data-testid="connection">stale</span>
  {:else}
    <span data-testid="connection">live</span>
    <span>{live.state?.latency_ms.toFixed(0)} ms</span>
  {/if}
  {#if age !== null && live.stale}<span>last {(age / 1000).toFixed(0)} s ago</span>{/if}
  <span data-testid="phase">{live.state?.phase ?? "—"}</span>
  {#if live.state?.settled}<span>settled</span>{/if}
  {#if app.status?.recording}<span class="rec" data-testid="recording">● REC {app.status.recording.seconds.toFixed(0)} s</span>{/if}
</a>

<style>
  .strip {
    display: flex;
    gap: 12px;
    align-items: center;
    padding: 6px 12px;
    font-size: 14px;
    color: var(--text);
    background: var(--panel);
    border-bottom: 1px solid var(--line);
    text-decoration: none;
    min-height: 32px;
  }
  .strip.bad {
    background: var(--bad-bg);
  }
  .dot {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: var(--bad);
  }
  .dot.ok {
    background: var(--good);
  }
  .rec {
    color: var(--bad);
    font-weight: 600;
    margin-left: auto;
  }
</style>
