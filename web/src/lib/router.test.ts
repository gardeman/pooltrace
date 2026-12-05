import { describe, expect, it } from "vitest";
import { href, parseHash } from "./router.svelte";

describe("router", () => {
  it("parses hash routes", () => {
    expect(parseHash("#/setup/table")).toEqual({ section: "setup", sub: "table" });
    expect(parseHash("#/jobs/abc123")).toEqual({ section: "jobs", sub: "abc123" });
    expect(parseHash("#/status")).toEqual({ section: "status", sub: null });
    expect(parseHash("#/connect")).toEqual({ section: "connect", sub: null });
  });

  it("falls back to Play", () => {
    expect(parseHash("")).toEqual({ section: "play", sub: null });
    expect(parseHash("#/nowhere/x")).toEqual({ section: "play", sub: null });
  });

  it("builds links", () => {
    expect(href("review", "clips")).toBe("#/review/clips");
    expect(href("play")).toBe("#/play");
  });
});
