// End-to-end tests (ADR-0013): headless Chromium against a real pooltrace serve on a
// synthetic table (e2e/serve_fixture.py). Build the app first (pnpm build).
import { defineConfig } from "@playwright/test";

export const PORT = 8765;
export const TOKEN = "e2e-token";

export default defineConfig({
  testDir: "e2e",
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
  webServer: {
    command: `uv run --frozen python e2e/serve_fixture.py --port ${PORT} --token ${TOKEN}`,
    url: `http://127.0.0.1:${PORT}/`,
    timeout: 180_000,
    reuseExistingServer: false,
    stdout: "ignore",
    stderr: "pipe",
  },
});
