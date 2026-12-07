// End-to-end tests (ADR-0013): headless Chromium against a real pooltrace serve on a
// synthetic table (e2e/serve_fixture.py). Build the app first (pnpm build).
import { defineConfig } from "@playwright/test";

export const PORT = 8765;
export const TOKEN = "e2e-token";
/** The servers that stage a missing or misconfigured start, by scenario (e2e/serve_fixture.py). */
export const SCENARIO_PORTS = {
  nocamera: 8766,
  uncalibrated: 8767,
  mismatch: 8768,
  empty: 8769,
} as const;

const server = (port: number, scenario: string) => ({
  command: `uv run --frozen python e2e/serve_fixture.py --port ${port} --token ${TOKEN} --scenario ${scenario}`,
  url: `http://127.0.0.1:${port}/`,
  timeout: 180_000,
  reuseExistingServer: false,
  stdout: "ignore" as const,
  stderr: "pipe" as const,
});

export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/ready.ts",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: process.env.CI ? [["list"]] : [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    viewport: { width: 1280, height: 800 },
    trace: "retain-on-failure",
  },
  webServer: [
    server(PORT, "ok"),
    ...Object.entries(SCENARIO_PORTS).map(([scenario, port]) => server(port, scenario)),
  ],
});
