<script lang="ts">
import type { Banner } from "../lib/banners";

let { banners }: { banners: Banner[] } = $props();
</script>

{#each banners as banner (banner.id)}
  <div class="banner {banner.kind}" data-testid="banner-{banner.id}" role={banner.kind === "error" ? "alert" : "status"}>
    <span>{banner.text}</span>
    {#if banner.action}<a href={banner.action.href}>{banner.action.label}</a>{/if}
  </div>
{/each}

<style>
  .banner {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 16px;
    align-items: center;
    justify-content: space-between;
    padding: 8px 12px;
    font-size: 14px;
  }
  .error {
    background: var(--bad-bg);
  }
  .warning {
    background: var(--warn-bg);
  }
  .info {
    background: var(--info-bg);
  }
  a {
    color: var(--accent);
    font-weight: 600;
    min-height: 32px;
    display: inline-flex;
    align-items: center;
  }
</style>
