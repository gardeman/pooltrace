// The app's shared state: the API client, the live connection, and the status and jobs
// polled from the server (ADR-0013).
import { Api } from "./api";
import { Live } from "./live.svelte";
import type { Job, Projection, Status } from "./types";

const STATUS_MS = 2000;

export class AppState {
  api: Api;
  live: Live;
  status = $state<Status | null>(null);
  jobs = $state<Job[]>([]);
  projection = $state<Projection | null>(null);
  error = $state("");
  private timer: ReturnType<typeof setInterval> | null = null;
  private calibrationFile: string | null | undefined = undefined;

  constructor(
    readonly token: string,
    location: Location,
  ) {
    this.api = new Api(token);
    this.live = new Live(() => this.api.socketUrl("/ws/state", location));
  }

  start(): void {
    this.live.start();
    void this.poll();
    this.timer = setInterval(() => void this.poll(), STATUS_MS);
  }

  stop(): void {
    this.live.stop();
    if (this.timer) clearInterval(this.timer);
  }

  async poll(): Promise<void> {
    try {
      const [status, jobs] = await Promise.all([
        this.api.get<Status>("/api/status"),
        this.api.get<Job[]>("/api/jobs"),
      ]);
      this.status = status;
      this.jobs = jobs;
      this.error = "";
      if (status.calibration_file !== this.calibrationFile) {
        this.calibrationFile = status.calibration_file;
        this.projection = status.calibrated
          ? await this.api.get<Projection>("/api/calibration/projection")
          : null;
      }
    } catch (error) {
      this.error = error instanceof Error ? error.message : String(error);
    }
  }
}
