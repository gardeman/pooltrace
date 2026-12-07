// Waits until every pooltrace serve has set its engine up (state is no longer "starting"):
// the servers answer HTTP before the physics is warmed up, which takes about 20 s when
// numba's cache is cold, and the first test would otherwise race it.
import { PORT, SCENARIO_PORTS, TOKEN } from "../playwright.config";

async function ready(port: number): Promise<void> {
  const deadline = Date.now() + 120_000;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/api/status`, {
        headers: { Authorization: `Bearer ${TOKEN}` },
      });
      const { state } = (await response.json()) as { state: string };
      if (state !== "starting") return;
    } catch {
      // not answering yet
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`the server on port ${port} never finished starting`);
}

export default async function globalSetup(): Promise<void> {
  await Promise.all([PORT, ...Object.values(SCENARIO_PORTS)].map(ready));
}
