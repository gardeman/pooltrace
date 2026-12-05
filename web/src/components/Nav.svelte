<script lang="ts">
import type { Section } from "../lib/router.svelte";

let { current, running = 0 }: { current: Section; running?: number } = $props();
const items: { section: Section; label: string; icon: string }[] = [
  { section: "play", label: "Play", icon: "▶" },
  { section: "setup", label: "Setup", icon: "⚙" },
  { section: "review", label: "Review", icon: "⏵" },
  { section: "jobs", label: "Jobs", icon: "≡" },
  { section: "status", label: "Status", icon: "ⓘ" },
];
</script>

<nav aria-label="Sections" data-testid="nav">
  {#each items as item (item.section)}
    <a href="#/{item.section}" class:active={current === item.section} aria-current={current === item.section ? "page" : undefined}>
      <span class="icon" aria-hidden="true">{item.icon}</span>
      <span>{item.label}</span>
      {#if item.section === "jobs" && running > 0}<span class="badge" data-testid="jobs-badge">{running}</span>{/if}
    </a>
  {/each}
</nav>

<style>
  nav {
    display: flex;
    background: var(--panel);
    border-top: 1px solid var(--line);
  }
  a {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 2px;
    min-height: 56px;
    color: var(--muted);
    text-decoration: none;
    font-size: 12px;
    position: relative;
  }
  a.active {
    color: var(--accent);
  }
  .icon {
    font-size: 20px;
  }
  .badge {
    position: absolute;
    top: 6px;
    right: calc(50% - 22px);
    background: var(--accent);
    color: var(--bg);
    border-radius: 9px;
    padding: 0 6px;
    font-size: 11px;
  }
  @media (min-width: 768px) {
    nav {
      flex-direction: column;
      border-top: none;
      border-right: 1px solid var(--line);
      width: 80px;
    }
    a {
      flex: none;
      min-height: 72px;
    }
  }
</style>
