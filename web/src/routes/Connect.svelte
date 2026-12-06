<script lang="ts">
import { Api, tokenAccepted } from "../lib/api";

let {
  initialError = "",
  onconnect,
}: { initialError?: string; onconnect: (token: string) => void } = $props();
let token = $state("");
let failure = $state("");
let error = $derived(failure || initialError);
let busy = $state(false);

async function connect(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  busy = true;
  try {
    if (await tokenAccepted(new Api(token.trim()))) onconnect(token.trim());
    else failure = "That token is not accepted. Use the one pooltrace serve printed.";
  } catch (problem) {
    failure = `Cannot reach pooltrace serve: ${problem instanceof Error ? problem.message : problem}`;
  } finally {
    busy = false;
  }
}
</script>

<main class="connect" data-testid="connect">
  <h1>pooltrace</h1>
  <p>Enter the access token that <code>pooltrace serve</code> printed, or open the link it printed.</p>
  <form onsubmit={connect}>
    <label for="token">Access token</label>
    <input id="token" name="token" bind:value={token} autocomplete="off" autocapitalize="off" spellcheck="false" required />
    <button type="submit" disabled={busy || !token.trim()}>Connect</button>
  </form>
  {#if error}<p class="error" role="alert" data-testid="connect-error">{error}</p>{/if}
</main>

<style>
  .connect {
    max-width: 420px;
    margin: 10vh auto;
    padding: 16px;
    display: grid;
    gap: 12px;
  }
  form {
    display: grid;
    gap: 8px;
  }
  .error {
    color: var(--bad);
  }
</style>
