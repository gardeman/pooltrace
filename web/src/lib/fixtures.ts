// Sample messages for the tests, shaped like pooltrace serve's (state.py, engine.py).
import type { StateMessage, Status } from "./types";

export function stateMessage(overrides: Partial<StateMessage> = {}): StateMessage {
  return {
    frame: 10,
    captured: 1000,
    published: 1000.04,
    latency_ms: 40,
    calibrated: true,
    phase: "idle",
    settled: true,
    balls: [
      { id: 1, position_mm: [500, 495], velocity_mm_s: [0, 0], cue: true, visible: true },
      { id: 2, position_mm: [1000, 495], velocity_mm_s: [0, 0], cue: false, visible: true },
    ],
    cue_aim: null,
    aim_point_mm: [1000, 495],
    summary: "mouse aim: hits 2 (100%)",
    prediction: {
      aim: [1, 0],
      object_ball: 2,
      ghost_mm: [942.85, 495],
      paths: [
        {
          ball: 1,
          cue: true,
          points_mm: [
            [500, 495],
            [942.85, 495],
          ],
        },
        {
          ball: 2,
          cue: false,
          points_mm: [
            [1000, 495],
            [1980, 495],
          ],
        },
      ],
      events: [
        { kind: "contact", ball: 1, position_mm: [942.85, 495], other: 2, confidence: 1 },
        { kind: "stop", ball: 1, position_mm: [950, 495], other: null, confidence: 1 },
        { kind: "pocket", ball: 2, position_mm: [1980, 495], other: 3, confidence: 0.5 },
      ],
      dimmed: false,
    },
    settings: {
      model: "physical",
      profile: null,
      cue_elevation_deg: 10,
      speed_mm_s: 1500,
      follow: 0,
      side: 0,
    },
    settings_version: 0,
    ...overrides,
  };
}

export function status(overrides: Partial<Status> = {}): Status {
  return {
    state: "running",
    error: "",
    source: { camera: null, video: "clips/table.avi", loop: true },
    source_fps: 30,
    frame: 10,
    image_size: [1920, 1080],
    calibrated: true,
    calibration_file: "calibration.json",
    table: "7ft",
    drift: "ok: the outline matches",
    settings: {
      model: "physical",
      profile: null,
      cue_elevation_deg: 10,
      speed_mm_s: 1500,
      follow: 0,
      side: 0,
    },
    shot_settings: "1.50 m/s, centre",
    recording: null,
    timing: {
      frames: 10,
      frame_ms_median: 30,
      frame_ms_p95: 50,
      latency_ms_median: 31,
      latency_ms_p95: 51,
      processed_fps: 25,
    },
    ...overrides,
  };
}
