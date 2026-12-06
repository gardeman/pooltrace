// The states of the plan's section 4 as banners: what is wrong, and the fix.
import type { Job, Status } from "./types";

export type BannerKind = "error" | "warning" | "info";

export interface Banner {
  id: "disconnected" | "not-calibrated" | "drift" | "ended" | "failed" | "shot" | "job-running";
  kind: BannerKind;
  text: string;
  action?: { label: string; href: string };
}

export interface Situation {
  connected: boolean;
  stale: boolean;
  status: Status | null;
  phase: string | null;
  jobs: Job[];
}

export function bannersFor({ connected, stale, status, phase, jobs }: Situation): Banner[] {
  const banners: Banner[] = [];
  if (!connected || stale) {
    banners.push({
      id: "disconnected",
      kind: "error",
      text: "Not connected to pooltrace serve: reconnecting. The view is stale.",
    });
  }
  if (status?.state === "failed") {
    banners.push({
      id: "failed",
      kind: "error",
      text: `The engine stopped: ${status.error || "unknown error"}.`,
      action: { label: "Choose a source", href: "#/setup/source" },
    });
  } else if (status?.state === "ended") {
    banners.push({
      id: "ended",
      kind: "warning",
      text: "The clip has ended.",
      action: { label: "Choose a source", href: "#/setup/source" },
    });
  }
  if (status && !status.calibrated && status.state !== "failed") {
    banners.push({
      id: "not-calibrated",
      kind: "warning",
      text: "Not calibrated: no balls or prediction until the table is calibrated.",
      action: { label: "Calibrate the table", href: "#/setup/table" },
    });
  }
  if (status?.drift.startsWith("drifted")) {
    banners.push({
      id: "drift",
      kind: "warning",
      text: "The camera or table seems to have moved since calibration.",
      action: { label: "Recalibrate the table", href: "#/setup/table" },
    });
  }
  if (phase === "shot") {
    banners.push({
      id: "shot",
      kind: "info",
      text: "Shot in progress: the prediction returns when the balls have settled.",
    });
  }
  const running = jobs.filter((job) => job.state === "running" || job.state === "queued");
  if (running.length) {
    const job = running[0];
    banners.push({
      id: "job-running",
      kind: "info",
      text: `${job.kind} running: ${Math.round(job.progress * 100)}%`,
      action: { label: "Open", href: `#/jobs/${job.id}` },
    });
  }
  return banners;
}
