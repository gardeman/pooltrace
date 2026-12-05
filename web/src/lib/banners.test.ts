import { describe, expect, it } from "vitest";
import { bannersFor, type Situation } from "./banners";
import { status } from "./fixtures";
import type { Job } from "./types";

const fine: Situation = {
  connected: true,
  stale: false,
  status: status(),
  phase: "idle",
  jobs: [],
};
const ids = (situation: Partial<Situation>) =>
  bannersFor({ ...fine, ...situation }).map((banner) => banner.id);

describe("banners for the plan's states", () => {
  it("shows nothing when all is well", () => {
    expect(ids({})).toEqual([]);
  });

  it("covers each state with its fix", () => {
    expect(ids({ connected: false })).toEqual(["disconnected"]);
    expect(ids({ stale: true })).toEqual(["disconnected"]);
    expect(ids({ status: status({ calibrated: false, calibration_file: null }) })).toEqual([
      "not-calibrated",
    ]);
    expect(ids({ status: status({ drift: "drifted: the outline moved" }) })).toEqual(["drift"]);
    expect(ids({ status: status({ state: "ended" }) })).toEqual(["ended"]);
    expect(ids({ status: status({ state: "failed", error: "camera gone" }) })).toEqual(["failed"]);
    expect(ids({ phase: "shot" })).toEqual(["shot"]);
    const job = { id: "j1", kind: "replay", state: "running", progress: 0.4 } as Job;
    expect(ids({ jobs: [job] })).toEqual(["job-running"]);
  });

  it("links each fixable state to its screen", () => {
    const [banner] = bannersFor({ ...fine, status: status({ calibrated: false }) });
    expect(banner.action?.href).toBe("#/setup/table");
    const [running] = bannersFor({
      ...fine,
      jobs: [{ id: "j1", kind: "replay", state: "running", progress: 0.4 } as Job],
    });
    expect(running.text).toContain("40%");
    expect(running.action?.href).toBe("#/jobs/j1");
  });
});
