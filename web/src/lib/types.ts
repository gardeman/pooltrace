// Shapes of the free-form JSON the API returns (src/pooltrace/state.py, engine.py,
// server.py, jobs.py). The request bodies come from the generated api-types.ts.

export type Point = [number, number];

export interface Settings {
  model: "physical" | "geometric";
  profile: string | null;
  cue_elevation_deg: number;
  speed_mm_s: number;
  follow: number;
  side: number;
  shot?: string;
}

export interface Ball {
  id: number;
  position_mm: Point;
  velocity_mm_s: Point;
  cue: boolean;
  visible: boolean;
}

export interface PathOfBall {
  ball: number;
  cue: boolean;
  points_mm: Point[];
}

export interface ShotEvent {
  kind: "contact" | "cushion" | "pocket" | "miss" | "stop";
  ball: number;
  position_mm: Point;
  other: number | null;
  confidence: number;
}

export interface Prediction {
  aim: Point;
  object_ball: number | null;
  ghost_mm: Point | null;
  paths: PathOfBall[];
  events: ShotEvent[];
  dimmed: boolean;
}

export type Phase = "waiting" | "idle" | "aiming" | "shot";

/** One message of /ws/state. */
export interface StateMessage {
  frame: number;
  captured: number;
  published: number;
  latency_ms: number;
  calibrated: boolean;
  phase: Phase | null;
  settled: boolean | null;
  balls: Ball[];
  cue_aim: { direction: Point; locked: boolean; elevation_deg: number } | null;
  aim_point_mm: Point | null;
  summary: string | null;
  prediction: Prediction | null;
  settings: Settings;
  settings_version: number;
}

export interface Timing {
  frames: number;
  frame_ms_median: number | null;
  frame_ms_p95: number | null;
  latency_ms_median: number | null;
  latency_ms_p95: number | null;
  processed_fps: number;
}

export interface Status {
  state: "starting" | "running" | "idle" | "ended" | "failed";
  error: string;
  source: { camera: number | null; video: string | null; loop: boolean };
  source_fps: number;
  frame: number | null;
  image_size: [number, number] | null;
  calibrated: boolean;
  calibration_file: string | null;
  table: string | null;
  drift: string;
  settings: Settings;
  shot_settings: string;
  recording: { path: string; seconds: number; stills: number } | null;
  timing: Timing;
}

export interface Projection {
  homography: number[][];
  height_mm: number;
  image_size: [number, number];
  table_mm: [number, number];
}

export interface Job {
  id: string;
  kind: string;
  state: "queued" | "running" | "done" | "failed";
  done: number;
  total: number;
  progress: number;
  report: string;
  error: string;
  result: Record<string, unknown>;
}

export interface Clip {
  path: string;
  bytes: number;
  frames: number;
}

export interface ProfileEntry {
  file: string | null;
  name: string;
  table_mm: [number, number];
  rolling_resistance: number;
  cushion_restitution: number;
}

export interface CalibrationEntry {
  file: string;
  kind: "table" | "camera";
  table?: string;
  created_at?: string;
  in_use?: boolean;
  image_size?: [number, number];
}

export interface CameraEntry {
  index: number;
  in_use: boolean;
  size: [number, number] | null;
}

export interface LabelsEntry {
  file: string;
  shots: number;
  table: string | null;
  fov_deg: number | null;
}

export interface TableProposal {
  corners_px: Point[] | null;
  confidence: number;
  confident: boolean;
  reason: string;
  size: string | null;
}
