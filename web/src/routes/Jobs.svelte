<script lang="ts">
import type { AppState } from "../lib/app.svelte";

let { app, selected = null }: { app: AppState; selected?: string | null } = $props();
let job = $derived(selected ? app.jobs.find((item) => item.id === selected) : null);
</script>

<main class="page" data-testid="jobs">
  <h1>Jobs</h1>
  {#if job}
    <p><a href="#/jobs">All jobs</a></p>
    <h2>{job.kind} <span class="muted">{job.id}</span></h2>
    <p data-testid="job-state">{job.state}</p>
    <progress max="1" value={job.progress} data-testid="job-progress">{Math.round(job.progress * 100)}%</progress>
    <p>{job.done} of {job.total} frames</p>
    {#if job.error}<p class="error" role="alert">{job.error}</p>{/if}
    {#if job.report}<pre data-testid="job-report">{job.report}</pre>{/if}
  {:else if app.jobs.length}
    <ul class="list">
      {#each [...app.jobs].reverse() as item (item.id)}
        <li>
          <a href="#/jobs/{item.id}">{item.kind}</a>
          <span>{item.state}</span>
          <progress max="1" value={item.progress}></progress>
        </li>
      {/each}
    </ul>
  {:else}
    <p class="muted">No jobs yet. Start one from <a href="#/review/replay">Review</a>.</p>
  {/if}
</main>

<style>
  .list {
    list-style: none;
    padding: 0;
    display: grid;
    gap: 8px;
  }
  .list li {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 4px 12px;
    align-items: center;
  }
  .list progress,
  progress {
    width: 100%;
    grid-column: 1 / -1;
  }
  pre {
    white-space: pre-wrap;
    background: var(--panel);
    padding: 12px;
    overflow-x: auto;
    font-size: 12px;
  }
  .error {
    color: var(--bad);
  }
</style>
