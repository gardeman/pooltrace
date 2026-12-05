// Each state of the plan's section 4 rendered as UI (Banners, StatusStrip, Connect).
import { fireEvent, render, screen } from "@testing-library/svelte";
import { describe, expect, it, vi } from "vitest";
import { bannersFor } from "../lib/banners";
import { status } from "../lib/fixtures";
import type { Job } from "../lib/types";
import Connect from "../routes/Connect.svelte";
import Banners from "./Banners.svelte";

const base = { connected: true, stale: false, status: status(), phase: "idle", jobs: [] as Job[] };

describe("state banners", () => {
  it.each([
    ["disconnected", { connected: false }, "reconnecting"],
    ["not-calibrated", { status: status({ calibrated: false }) }, "Calibrate the table"],
    ["drift", { status: status({ drift: "drifted: moved" }) }, "Recalibrate the table"],
    ["ended", { status: status({ state: "ended" }) }, "Choose a source"],
    ["failed", { status: status({ state: "failed", error: "camera gone" }) }, "camera gone"],
    ["shot", { phase: "shot" }, "Shot in progress"],
    [
      "job-running",
      { jobs: [{ id: "j", kind: "replay", state: "running", progress: 0.5 } as Job] },
      "50%",
    ],
  ])("shows %s", (id, situation, text) => {
    render(Banners, { banners: bannersFor({ ...base, ...situation }) });
    expect(screen.getByTestId(`banner-${id}`).textContent).toContain(text);
  });
});

describe("Connect", () => {
  it("refuses a wrong token and says so", async () => {
    globalThis.fetch = vi.fn(
      async () => new Response(JSON.stringify({ detail: "no" }), { status: 401 }),
    );
    const onconnect = vi.fn();
    render(Connect, { onconnect });
    await fireEvent.input(screen.getByLabelText("Access token"), { target: { value: "wrong" } });
    await fireEvent.submit(
      screen.getByRole("button", { name: "Connect" }).closest("form") as HTMLFormElement,
    );
    expect(await screen.findByTestId("connect-error")).toHaveProperty(
      "textContent",
      expect.stringContaining("not accepted"),
    );
    expect(onconnect).not.toHaveBeenCalled();
  });

  it("connects with an accepted token", async () => {
    globalThis.fetch = vi.fn(async () => new Response("{}", { status: 200 }));
    const onconnect = vi.fn();
    render(Connect, { onconnect });
    await fireEvent.input(screen.getByLabelText("Access token"), { target: { value: " good " } });
    await fireEvent.submit(
      screen.getByRole("button", { name: "Connect" }).closest("form") as HTMLFormElement,
    );
    await vi.waitFor(() => expect(onconnect).toHaveBeenCalledWith("good"));
  });
});
