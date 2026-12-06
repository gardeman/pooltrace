<script lang="ts">
import { onDestroy } from "svelte";
import Banners from "./components/Banners.svelte";
import Nav from "./components/Nav.svelte";
import StatusStrip from "./components/StatusStrip.svelte";
import { Api, tokenAccepted } from "./lib/api";
import { AppState } from "./lib/app.svelte";
import { bannersFor } from "./lib/banners";
import { router } from "./lib/router.svelte";
import { clearToken, loadToken, saveToken, takeTokenFromUrl } from "./lib/token";
import Connect from "./routes/Connect.svelte";
import Jobs from "./routes/Jobs.svelte";
import Play from "./routes/Play.svelte";
import Review from "./routes/Review.svelte";
import Setup from "./routes/Setup.svelte";
import Status from "./routes/Status.svelte";

let app = $state<AppState | null>(null);
let connectError = $state("");
const stopRouter = router.start();

async function connect(token: string): Promise<void> {
  saveToken(localStorage, token);
  app?.stop();
  const next = new AppState(token, location);
  next.start();
  app = next;
  if (!location.hash || router.route.section === "connect") router.go("play");
}

async function startUp(): Promise<void> {
  const token = takeTokenFromUrl(location, history) ?? loadToken(localStorage);
  if (!token) return;
  try {
    if (await tokenAccepted(new Api(token))) await connect(token);
    else {
      clearToken(localStorage);
      connectError =
        "That token is not accepted. pooltrace serve may have been restarted with a new one: enter the token it printed.";
    }
  } catch (problem) {
    connectError = `Cannot reach pooltrace serve: ${problem instanceof Error ? problem.message : problem}`;
  }
}

void startUp();
onDestroy(() => {
  stopRouter();
  app?.stop();
});

let banners = $derived(
  app
    ? bannersFor({
        connected: app.live.connected,
        stale: app.live.stale,
        status: app.status,
        phase: app.live.state?.phase ?? null,
        jobs: app.jobs,
      })
    : [],
);
let running = $derived(
  app ? app.jobs.filter((job) => job.state === "running" || job.state === "queued").length : 0,
);
</script>

{#if !app || router.route.section === "connect"}
  <Connect initialError={connectError} onconnect={connect} />
{:else}
  <div class="shell">
    <div class="rail"><Nav current={router.route.section} {running} /></div>
    <div class="main">
      <StatusStrip {app} />
      <Banners {banners} />
      <div class="content">
        {#if router.route.section === "play"}
          <Play {app} />
        {:else if router.route.section === "setup"}
          <Setup {app} step={router.route.sub} />
        {:else if router.route.section === "review"}
          <Review {app} tab={router.route.sub} />
        {:else if router.route.section === "jobs"}
          <Jobs {app} selected={router.route.sub} />
        {:else}
          <Status {app} />
        {/if}
      </div>
    </div>
  </div>
{/if}

<style>
  .shell {
    display: flex;
    flex-direction: column-reverse;
    min-height: 100dvh;
  }
  .rail {
    position: sticky;
    bottom: 0;
    z-index: 2;
  }
  .main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
  }
  .content {
    flex: 1;
  }
  @media (min-width: 768px) {
    .shell {
      flex-direction: row;
    }
    .rail {
      position: sticky;
      top: 0;
      height: 100dvh;
    }
  }
</style>
