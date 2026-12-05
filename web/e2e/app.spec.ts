// The web app against a real pooltrace serve on a synthetic table (ADR-0013).
// SCREENSHOTS_DIR=../doc/images also saves the documentation's screenshots.
import { expect, type Page, test } from "@playwright/test";
import { TOKEN } from "../playwright.config";

const shots = process.env.SCREENSHOTS_DIR;

async function screenshot(page: Page, name: string): Promise<void> {
  await page.evaluate(() => window.scrollTo(0, 0));
  if (shots) await page.screenshot({ path: `${shots}/web-${name}.jpg`, type: "jpeg", quality: 80 });
}

async function openLive(page: Page, hash = "#/play"): Promise<void> {
  await page.goto(`/?token=${TOKEN}${hash}`);
  await expect(page.getByTestId("connection")).toHaveText("live");
}

/** Whether the canvas has anything drawn on it. */
async function drawnPixels(page: Page, testId: string): Promise<number> {
  return page.getByTestId(testId).evaluate((canvas: HTMLCanvasElement) => {
    const data = canvas.getContext("2d")?.getImageData(0, 0, canvas.width, canvas.height).data;
    let count = 0;
    for (let i = 3; data && i < data.length; i += 4) if (data[i] > 0) count += 1;
    return count;
  });
}

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path, { headers: { Authorization: `Bearer ${TOKEN}` } });
  expect(response.ok()).toBe(true);
  return (await response.json()) as T;
}

test("refuses a wrong token, then connects with the right one", async ({ page }) => {
  await page.goto("/?token=wrong#/play");
  await expect(page.getByTestId("connect-error")).toContainText("not accepted");
  expect(page.url()).not.toContain("token=");
  await page.getByLabel("Access token").fill(TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("connection")).toHaveText("live");
  await expect(page.getByTestId("play")).toBeVisible();
  // Status links to Connect, to switch to another token.
  await page.goto("/#/status");
  await page.getByTestId("change-token").click();
  await expect(page).toHaveURL(/#\/connect$/);
  await page.getByLabel("Access token").fill(TOKEN);
  await page.getByRole("button", { name: "Connect" }).click();
  await expect(page.getByTestId("play")).toBeVisible();
});

test("Play draws the live state over the video and aims by a click", async ({ page }) => {
  await openLive(page);
  await expect.poll(() => drawnPixels(page, "canvas-camera")).toBeGreaterThan(500);
  await expect(page.locator('img[alt="Live camera"]')).toHaveJSProperty("complete", true);
  const canvas = page.getByTestId("canvas-camera");
  const box = await canvas.boundingBox();
  if (!box) throw new Error("no canvas");
  await canvas.click({ position: { x: box.width * 0.75, y: box.height * 0.5 } });
  await expect(page.getByTestId("summary")).toContainText("mouse aim");
  // Aim at the object ball nearest the cue ball, read from the live state, for a contact.
  const balls = await page.evaluate(
    (url) =>
      new Promise<{ position_mm: [number, number]; cue: boolean }[]>((resolve) => {
        const socket = new WebSocket(url);
        socket.onmessage = (event) => {
          const state = JSON.parse(event.data);
          if (state.balls.some((ball: { cue: boolean }) => ball.cue)) {
            socket.close();
            resolve(state.balls);
          }
        };
      }),
    `ws://${new URL(page.url()).host}/ws/state?token=${TOKEN}`,
  );
  const cue = balls.find((ball) => ball.cue);
  if (!cue) throw new Error("no cue ball");
  const [target] = balls
    .filter((ball) => !ball.cue)
    .sort(
      (a, b) =>
        Math.hypot(a.position_mm[0] - cue.position_mm[0], a.position_mm[1] - cue.position_mm[1]) -
        Math.hypot(b.position_mm[0] - cue.position_mm[0], b.position_mm[1] - cue.position_mm[1]),
    );
  const aimed = await page.request.put("/api/aim", {
    headers: { Authorization: `Bearer ${TOKEN}` },
    data: { point_mm: target.position_mm },
  });
  expect(aimed.ok()).toBe(true);
  await expect(page.getByTestId("summary")).toContainText("hits");
  await page.getByRole("button", { name: "Both" }).click();
  await expect.poll(() => drawnPixels(page, "canvas-top")).toBeGreaterThan(500);
  await screenshot(page, "play");
});

test("changes the speed and the cue-tip offset", async ({ page }) => {
  await openLive(page);
  await page.getByRole("button", { name: "firm" }).click();
  await expect(page.getByTestId("speed-value")).toHaveText("3.50 m/s");
  const picker = page.getByTestId("tip-picker");
  const box = await picker.boundingBox();
  if (!box) throw new Error("no tip picker");
  await picker.click({ position: { x: box.width / 2, y: box.height * 0.2 } });
  await expect(page.getByTestId("tip-text")).toContainText("follow");
  await expect
    .poll(
      async () =>
        (await api<{ settings: { follow: number; speed_mm_s: number } }>(page, "/api/status"))
          .settings,
    )
    .toMatchObject({ speed_mm_s: 3500 });
  const { settings } = await api<{ settings: { follow: number } }>(page, "/api/status");
  expect(settings.follow).toBeGreaterThan(0);
  // Two changes in quick succession are both applied.
  await page.getByRole("button", { name: "Centre hit" }).click();
  await page.getByRole("button", { name: "medium" }).click();
  await expect
    .poll(
      async () =>
        (
          await api<{ settings: { follow: number; side: number; speed_mm_s: number } }>(
            page,
            "/api/status",
          )
        ).settings,
    )
    .toMatchObject({ follow: 0, side: 0, speed_mm_s: 2000 });
});

test("calibrates the table step by step", async ({ page }) => {
  await openLive(page, "#/setup/table");
  await page.getByTestId("detect").click();
  await expect(page.getByTestId("detect-result")).toContainText("found");
  await expect(page.getByTestId("corners").locator("circle")).toHaveCount(4);
  await screenshot(page, "setup-table");
  await page.getByTestId("save-table").click();
  await expect(page.getByTestId("table-calibrated")).toContainText("calibration.json (7ft)");
});

test("starts a replay job and follows its progress", async ({ page }) => {
  await openLive(page, "#/review/replay");
  await page.getByLabel("clips/table.avi").check();
  await page.getByLabel(/Calibration/).fill("calibration.json");
  await expect(page.getByTestId("labels")).toHaveValue("labels.json");
  await page.getByTestId("start-replay").click();
  await expect(page).toHaveURL(/#\/jobs\/[0-9a-f]+$/);
  await expect(page.getByTestId("job-progress")).toBeVisible();
  await expect(page.getByTestId("job-state")).toHaveText("done", { timeout: 45_000 });
  await expect(page.getByTestId("job-report")).toContainText("total:");
  await screenshot(page, "job");
});

test("fits a 390 px wide phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openLive(page);
  const nav = await page.getByTestId("nav").boundingBox();
  expect(nav && nav.y).toBeGreaterThan(844 / 2);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  const live = await page.getByTestId("live-camera").boundingBox();
  expect(live && live.width).toBeLessThanOrEqual(390);
  for (const button of await page.getByTestId("shot-panel").getByRole("button").all()) {
    const size = await button.boundingBox();
    expect(size && size.height).toBeGreaterThanOrEqual(48);
  }
  await expect.poll(() => drawnPixels(page, "canvas-camera")).toBeGreaterThan(200);
  await screenshot(page, "phone");
});
