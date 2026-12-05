// The pooltrace web app (ADR-0013). `pnpm dev` proxies the API to a running
// `pooltrace serve` on port 8000; `pnpm build` writes dist/, which pooltrace serve serves.
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig } from "vitest/config";

const server = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [svelte()],
  base: "./",
  build: { outDir: "dist", emptyOutDir: true, sourcemap: true },
  server: {
    proxy: {
      "/api": server,
      "/stream": server,
      "/ws": { target: server.replace("http", "ws"), ws: true },
    },
  },
  resolve: process.env.VITEST ? { conditions: ["browser"] } : undefined,
  test: {
    environment: "happy-dom",
    include: ["src/**/*.test.ts"],
    setupFiles: ["@testing-library/svelte/vitest"],
  },
});
