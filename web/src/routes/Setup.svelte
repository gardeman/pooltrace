<script lang="ts">
import type { AppState } from "../lib/app.svelte";
import type {
  CalibrationEntry,
  CameraEntry,
  Clip,
  Point,
  ProfileEntry,
  TableProposal,
} from "../lib/types";

let { app, step = null }: { app: AppState; step?: string | null } = $props();
const steps = [
  ["source", "1 Source"],
  ["camera", "2 Camera"],
  ["table", "3 Table"],
  ["profile", "4 Profile"],
  ["calibrations", "Calibrations"],
] as const;
let current = $derived(steps.some(([id]) => id === step) ? step : "source");
let message = $state("");
let busy = $state(false);

async function act<T>(request: () => Promise<T>): Promise<T | undefined> {
  busy = true;
  try {
    const result = await request();
    message = "";
    await app.poll();
    return result;
  } catch (problem) {
    message = problem instanceof Error ? problem.message : String(problem);
    return undefined;
  } finally {
    busy = false;
  }
}

// Source
let cameras = $state<CameraEntry[] | null>(null);
let clips = $state<Clip[]>([]);
let clip = $state("");
let loop = $state(true);

// Camera
let pattern = $state("9x6");
let square = $state(25);
let session = $state<{ views: number; needed: number; found: boolean | null } | null>(null);
let cameraResult = $state<{ rms_error_px: number; file: string } | null>(null);

// Table
let frameUrl = $state("");
let noFrame = $state(false);
let proposal = $state<TableProposal | null>(null);
let corners = $state<Point[]>([]);
let size = $state("7ft");
let dragging = $state<number | null>(null);
let imageSize = $derived<[number, number]>(app.status?.image_size ?? [1920, 1080]);

// Profiles and calibrations
let profiles = $state<ProfileEntry[]>([]);
let calibrations = $state<CalibrationEntry[]>([]);

$effect(() => {
  if (current === "source") {
    void act(async () => {
      clips = await app.api.get<Clip[]>("/api/clips");
      clip ||= clips[0]?.path ?? "";
    });
  }
  if (current === "profile")
    void act(async () => (profiles = await app.api.get<ProfileEntry[]>("/api/profiles")));
  if (current === "calibrations")
    void act(
      async () => (calibrations = await app.api.get<CalibrationEntry[]>("/api/calibrations")),
    );
  if (current === "table") refreshFrame();
});

function refreshFrame(): void {
  noFrame = false;
  frameUrl = app.api.url("/api/frame.jpg", { width: 1280, t: Date.now() });
}

async function detect(): Promise<void> {
  refreshFrame();
  const result = await act(() => app.api.post<TableProposal>("/api/setup/table/detect", {}));
  if (result) {
    proposal = result;
    corners = result.corners_px ?? [];
    if (result.size) size = result.size;
  }
}

function moveCorner(event: PointerEvent): void {
  if (dragging === null) return;
  const svg = event.currentTarget as SVGSVGElement;
  const rect = svg.getBoundingClientRect();
  const x = ((event.clientX - rect.left) / rect.width) * imageSize[0];
  const y = ((event.clientY - rect.top) / rect.height) * imageSize[1];
  corners = corners.map((corner, index) => (index === dragging ? [x, y] : corner));
}

let moved = $derived(
  proposal?.corners_px != null &&
    corners.some((corner, index) => {
      const original = proposal?.corners_px?.[index];
      return !original || Math.hypot(corner[0] - original[0], corner[1] - original[1]) > 0.5;
    }),
);

async function saveTable(): Promise<void> {
  const body = { size, ...(moved ? { corners_px: corners } : {}) };
  const saved = await act(() => app.api.post("/api/setup/table/accept", body));
  if (saved) {
    message = "";
    proposal = null;
  }
}
</script>

<main class="page" data-testid="setup">
  <h1>Setup</h1>
  <nav class="steps" aria-label="Setup steps">
    {#each steps as [id, label] (id)}
      <a href="#/setup/{id}" class:active={current === id}>
        {label}
        {#if id === "table" && app.status?.calibrated}<span class="done" data-testid="table-done">done</span>{/if}
      </a>
    {/each}
  </nav>

  {#if current === "source"}
    <section data-testid="setup-source">
      <h2>Source</h2>
      <p>Now: {app.status?.source.video ? `clip ${app.status.source.video}` : `webcam ${app.status?.source.camera ?? "—"}`}</p>
      <h3>Webcam</h3>
      {#if cameras === null}
        <button type="button" disabled={busy} onclick={() => act(async () => (cameras = await app.api.get<CameraEntry[]>("/api/cameras")))}>Find webcams</button>
      {:else if cameras.length === 0}
        <p class="muted">No webcam found. Check that the camera is plugged in and not in use by another app; on a Mac, allow the terminal that runs pooltrace serve to use the camera.</p>
      {:else}
        <ul class="list">
          {#each cameras as camera (camera.index)}
            <li>
              Webcam {camera.index}{camera.size ? ` (${camera.size[0]}×${camera.size[1]})` : ""}
              {#if camera.in_use}<span class="muted">in use</span>{:else}
                <button type="button" onclick={() => act(() => app.api.put("/api/source", { camera: camera.index }))}>Use</button>
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
      <h3>Clip</h3>
      <div class="row">
        <select bind:value={clip} aria-label="Clip">
          {#each clips as item (item.path)}<option value={item.path}>{item.path}</option>{/each}
        </select>
        <label><input type="checkbox" bind:checked={loop} /> loop</label>
        <button type="button" disabled={!clip || busy} onclick={() => act(() => app.api.put("/api/source", { video: clip, loop }))}>Play clip</button>
      </div>
    </section>
  {:else if current === "camera"}
    <section data-testid="setup-camera">
      <h2>Camera</h2>
      <p>Print the checkerboard (<a href="https://gardeman.github.io/pooltrace/checkerboard-9x6-25mm.pdf" target="_blank" rel="noreferrer">PDF</a>) at 100%, hold it flat in front of the camera in different positions, and grab a view each time.</p>
      {#if !session}
        <div class="row">
          <label>Pattern <input bind:value={pattern} size="5" /></label>
          <label>Square (mm) <input type="number" bind:value={square} min="1" /></label>
          <button type="button" disabled={busy} onclick={async () => {
            const started = await act(() => app.api.post("/api/setup/camera", { pattern, square_mm: square }));
            if (started) session = { views: 0, needed: 5, found: null };
          }}>Start</button>
        </div>
      {:else}
        <p data-testid="camera-views">{session.views} of {session.needed} views</p>
        <div class="row">
          <button type="button" class:good={session.found === true} class:bad={session.found === false} disabled={busy} onclick={async () => {
            const grabbed = await act(() => app.api.post<{ found: boolean; views: number; needed: number }>("/api/setup/camera/grab"));
            if (grabbed) session = { views: grabbed.views, needed: grabbed.needed, found: grabbed.found };
          }}>Grab view</button>
          <button type="button" disabled={busy || session.views < session.needed} onclick={async () => {
            const result = await act(() => app.api.post<{ rms_error_px: number; file: string }>("/api/setup/camera/finish", {}));
            if (result) { cameraResult = result; session = null; }
          }}>Calibrate</button>
          <button type="button" onclick={() => act(async () => { await app.api.delete("/api/setup/camera"); session = null; })}>Cancel</button>
        </div>
        {#if session.found === false}<p class="bad-text">No checkerboard in that view.</p>{/if}
      {/if}
      {#if cameraResult}<p>Saved {cameraResult.file}: RMS error {cameraResult.rms_error_px.toFixed(3)} px.</p>{/if}
    </section>
  {:else if current === "table"}
    <section data-testid="setup-table">
      <h2>Table</h2>
      <p>Put the cue ball on the table, then detect the playfield. Drag a corner if it is off.</p>
      <div class="frame" style="aspect-ratio: {imageSize[0]} / {imageSize[1]}">
        {#if frameUrl}<img src={frameUrl} alt="Current camera frame" onerror={() => (noFrame = true)} />{/if}
        {#if corners.length === 4}
          <svg
            viewBox="0 0 {imageSize[0]} {imageSize[1]}"
            preserveAspectRatio="none"
            role="application"
            aria-label="Playfield corners"
            onpointermove={moveCorner}
            onpointerup={() => (dragging = null)}
            data-testid="corners"
          >
            <polygon points={corners.map((c) => c.join(",")).join(" ")} fill="none" stroke="#7dff8a" stroke-width="4" />
            {#each corners as corner, index (index)}
              <circle
                cx={corner[0]}
                cy={corner[1]}
                r="24"
                fill="#7dff8a"
                fill-opacity="0.4"
                stroke="#7dff8a"
                stroke-width="4"
                role="button"
                tabindex="0"
                aria-label="Corner {index + 1}"
                onpointerdown={(event) => { dragging = index; (event.currentTarget as SVGCircleElement).ownerSVGElement?.setPointerCapture(event.pointerId); }}
              />
            {/each}
          </svg>
        {/if}
      </div>
      {#if noFrame}
        <p class="bad-text">No camera frame yet. <a href="#/setup/source">Choose a source</a> that delivers frames, then detect the table.</p>
      {/if}
      <div class="row">
        <button type="button" disabled={busy} onclick={detect} data-testid="detect">Detect table</button>
        {#if proposal}
          <span data-testid="detect-result">{proposal.confident ? "found" : "unsure"} (confidence {proposal.confidence.toFixed(2)})</span>
          <button type="button" onclick={() => (corners = proposal?.corners_px ?? [])} disabled={!moved}>Reset corners</button>
        {/if}
      </div>
      <div class="row">
        <label>Size
          <select bind:value={size} data-testid="size">
            <option value="7ft">7 ft</option>
            <option value="8ft">8 ft</option>
            <option value="9ft">9 ft</option>
          </select>
        </label>
        <button type="button" disabled={busy || corners.length !== 4} onclick={saveTable} data-testid="save-table">Save calibration</button>
      </div>
      {#if app.status?.calibrated}
        <p data-testid="table-calibrated">Calibrated: {app.status.calibration_file} ({app.status.table}).</p>
      {/if}
    </section>
  {:else if current === "profile"}
    <section data-testid="setup-profile">
      <h2>Table profile</h2>
      <ul class="list">
        {#each profiles as profile (profile.file ?? "default")}
          <li>
            <span><strong>{profile.name}</strong> · rolling {profile.rolling_resistance} · cushions {profile.cushion_restitution}</span>
            {#if (profile.file ?? null) === (app.status?.settings.profile ?? null)}
              <span class="muted">in use</span>
            {:else}
              <button type="button" onclick={() => act(() => app.api.put("/api/settings", { profile: profile.file ?? "" }))}>Use</button>
            {/if}
          </li>
        {/each}
      </ul>
      <p><a href="#/review/measure">Measure a table from clips</a></p>
    </section>
  {:else}
    <section data-testid="setup-calibrations">
      <h2>Calibrations</h2>
      <ul class="list">
        {#each calibrations as entry (entry.file)}
          <li>
            <span>{entry.file} · {entry.kind}{entry.table ? ` · ${entry.table}` : ""}</span>
            {#if entry.kind === "table"}
              {#if entry.in_use}<span class="muted">in use</span>{:else}
                <button type="button" onclick={() => act(() => app.api.put("/api/calibration", { file: entry.file }))}>Use</button>
              {/if}
            {/if}
          </li>
        {/each}
      </ul>
    </section>
  {/if}
  {#if message}
    <p class="bad-text" role="alert">
      {message}
      {#if message.includes("intrinsics.json")}<a href="#/setup/camera">Calibrate the camera first</a>{/if}
    </p>
  {/if}
</main>

<style>
  .steps {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 12px;
  }
  .steps a {
    padding: 10px 12px;
    border-radius: 6px;
    background: var(--panel);
    color: var(--text);
    text-decoration: none;
  }
  .done {
    margin-left: 6px;
    font-size: 12px;
    padding: 1px 6px;
    border-radius: 8px;
    background: var(--good);
    color: var(--bg);
  }
  .steps a.active {
    background: var(--accent);
    color: var(--bg);
  }
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    margin: 8px 0;
  }
  .list {
    list-style: none;
    padding: 0;
    display: grid;
    gap: 6px;
  }
  .list li {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    align-items: center;
    flex-wrap: wrap;
  }
  .frame {
    position: relative;
    width: 100%;
    background: #000;
  }
  .frame img,
  .frame svg {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
  }
  .frame svg circle {
    cursor: grab;
  }
  .good {
    outline: 2px solid var(--good);
  }
  .bad {
    outline: 2px solid var(--bad);
  }
  .bad-text {
    color: var(--bad);
  }
</style>
