<script lang="ts">
import type { Section } from "../lib/router.svelte";

let { current, running = 0 }: { current: Section; running?: number } = $props();
const items: { section: Section; label: string; icon: string }[] = [
  { section: "play", label: "Play", icon: "M8 5v14l11-7z" },
  { section: "setup", label: "Setup", icon: "M4 6h16M4 12h16M4 18h16M9 4v4M15 10v4M7 16v4" },
  { section: "review", label: "Review", icon: "M4 5h16v14H4zM10 9l5 3-5 3z" },
  { section: "jobs", label: "Jobs", icon: "M5 7h14M5 12h14M5 17h9" },
  {
    section: "status",
    label: "Status",
    icon: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 11v6M12 7.5v.5",
  },
];
</script>

<nav aria-label="Sections" data-testid="nav">
  {#each items as item (item.section)}
    <a href="#/{item.section}" class:active={current === item.section} aria-current={current === item.section ? "page" : undefined}>
      <svg class="icon" class:filled={item.section === "play"} viewBox="0 0 24 24" aria-hidden="true">
        <path d={item.icon} />
      </svg>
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
    width: 22px;
    height: 22px;
    fill: none;
    stroke: currentColor;
    stroke-width: 2;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .icon.filled {
    fill: currentColor;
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
      height: 100%;
    }
    a {
      flex: none;
      min-height: 72px;
    }
  }
</style>
