// The onboarding flow when something is missing or misconfigured (web-app principle 4: no
// dead ends). Each scenario is its own pooltrace serve (e2e/serve_fixture.py --scenario):
// every screen must say what is wrong and offer the way out, never a blank view or a raw error.
import { expect, type Page, test } from "@playwright/test";
import { PORT, SCENARIO_PORTS, TOKEN } from "../playwright.config";

const at = (port: number, hash = "#/play") => `http://127.0.0.1:${port}/?token=${TOKEN}${hash}`;

/** Whether the canvas has anything drawn on it. */
async function drawnPixels(page: Page, testId: string): Promise<number> {
  return page.getByTestId(testId).evaluate((canvas: HTMLCanvasElement) => {
    const data = canvas.getContext("2d")?.getImageData(0, 0, canvas.width, canvas.height).data;
    let count = 0;
    for (let i = 3; data && i < data.length; i += 4) if (data[i] > 0) count += 1;
    return count;
  });
}

test.describe("the webcam cannot be opened", () => {
  // The scenario's server keeps its state between tests: look first, recover last.
  test("a webcam that does not open is refused with its index, and the banner stays", async ({
    page,
  }) => {
    await page.goto(at(SCENARIO_PORTS.nocamera, "#/setup/source"));
    await page.getByRole("button", { name: "Find webcams" }).click();
    await expect(page.getByText("No webcam found.")).toBeVisible();
    // The way forward is stated, not just the absence.
    await expect(page.getByTestId("setup-source")).toContainText("Check that the camera is");
    await expect(page.getByTestId("banner-failed")).toContainText("could not open camera 99");
  });

  test("names the camera, links to the fix, and recovers when a clip is chosen", async ({
    page,
  }) => {
    await page.goto(at(SCENARIO_PORTS.nocamera));
    const banner = page.getByTestId("banner-failed");
    await expect(banner).toContainText("could not open camera 99");
    await banner.getByRole("link", { name: "Choose a source" }).click();
    await expect(page).toHaveURL(/#\/setup\/source$/);

    // Following the link must lead out of the failure, not to a dead end.
    await page.getByLabel("Clip").selectOption("clips/table.avi");
    await page.getByRole("button", { name: "Play clip" }).click();
    await expect(page.getByTestId("banner-failed")).toHaveCount(0);
    await page.goto(at(SCENARIO_PORTS.nocamera));
    await expect(page.getByTestId("connection")).toHaveText("live");
    await expect.poll(() => drawnPixels(page, "canvas-camera")).toBeGreaterThan(500);
  });
});

test.describe("a first run with nothing set up", () => {
  const empty = SCENARIO_PORTS.empty;

  test("Review says there are no clips and how to record one, on every tab", async ({ page }) => {
    await page.goto(at(empty, "#/review/clips"));
    await expect(page.getByTestId("clips")).toContainText("No clips in the data directory.");
    await expect(page.getByTestId("review").getByRole("link", { name: /record/i })).toBeVisible();
    for (const tab of ["replay", "measure"]) {
      await page.goto(at(empty, `#/review/${tab}`));
      await expect(page.getByTestId("review")).toContainText("No clips in the data directory.");
    }
  });

  test("Setup > Table says which file is missing and links to the camera step", async ({
    page,
  }) => {
    await page.goto(at(empty, "#/setup/table"));
    await expect(page.getByTestId("setup-table")).toContainText("No camera frame yet");
    await page.getByTestId("detect").click();
    const alert = page.getByTestId("setup").getByRole("alert");
    await expect(alert).toContainText("intrinsics.json");
    await alert.getByRole("link", { name: /calibrate the camera/i }).click();
    await expect(page).toHaveURL(/#\/setup\/camera$/);
  });

  test("Jobs is empty with a way to start one", async ({ page }) => {
    await page.goto(at(empty, "#/jobs"));
    await expect(page.getByText("No jobs yet.")).toBeVisible();
    await expect(page.getByRole("link", { name: "Review" }).first()).toBeVisible();
  });
});

test.describe("a clip but no calibration and no camera intrinsics", () => {
  const uncalibrated = SCENARIO_PORTS.uncalibrated;

  test("Play says the table is not calibrated and links to the table step", async ({ page }) => {
    await page.goto(at(uncalibrated));
    await expect(page.getByTestId("connection")).toHaveText("live");
    await expect(page.getByTestId("summary")).toHaveText("Not calibrated");
    const banner = page.getByTestId("banner-not-calibrated");
    await expect(banner).toContainText("Not calibrated");
    await banner.getByRole("link", { name: "Calibrate the table" }).click();
    await expect(page).toHaveURL(/#\/setup\/table$/);
  });

  test("detecting the table without intrinsics.json says what to do first", async ({ page }) => {
    await page.goto(at(uncalibrated, "#/setup/table"));
    await page.getByTestId("detect").click();
    const alert = page.getByTestId("setup").getByRole("alert");
    await expect(alert).toContainText("intrinsics.json");
    await alert.getByRole("link", { name: /calibrate the camera/i }).click();
    await expect(page).toHaveURL(/#\/setup\/camera$/);
  });
});

test.describe("the calibration does not match the table in view", () => {
  // Known gap, filed as #23: the drift check compares the outline, so a 9 ft table calibrated
  // as a 7 ft one passes it. Playwright's test.fail() keeps this documented and flips the
  // test (and the suite) red the day the app does say something.
  test.fail(true, "#23: the app does not detect a table size that does not match the table");

  test("warns that the configured size may be wrong", async ({ page }) => {
    await page.goto(at(SCENARIO_PORTS.mismatch));
    await expect(page.getByTestId("connection")).toHaveText("live");
    await expect(page.getByTestId("banner-size")).toBeVisible({ timeout: 2_000 });
  });

  test("the calibrated size is shown where the user starts (the camera view)", async ({ page }) => {
    await page.goto(at(SCENARIO_PORTS.mismatch));
    await expect(page.getByTestId("connection")).toHaveText("live");
    await expect(page.getByTestId("summary")).toContainText("7ft", { timeout: 2_000 });
  });
});

test.describe("starting a job that names a file that does not exist", () => {
  test("a replay with a missing calibration names the file", async ({ page }) => {
    await page.goto(at(PORT, "#/review/replay"));
    await page.getByLabel("clips/table.avi").check();
    await page.getByLabel(/Calibration/).fill("nope.json");
    await page.getByTestId("start-replay").click();
    const alert = page.getByTestId("review").getByRole("alert");
    await expect(alert).toContainText("nope.json");
    await expect(alert).not.toContainText("Traceback");
    await expect(page).toHaveURL(/#\/review\/replay$/);
  });

  test("a measurement opens its job, or is refused with a reason", async ({ page }) => {
    await page.goto(at(PORT, "#/review/measure"));
    await page.getByLabel("clips/table.avi").check();
    await page.getByTestId("start-measure").click();
    const alert = page.getByTestId("review").getByRole("alert");
    // Never a blank page: either the job page with its state, or an alert saying why not.
    await expect(alert.or(page.getByTestId("job-state"))).toBeVisible();
  });
});

test.describe("the access token", () => {
  test("opening the app without a token shows how to get one", async ({ page }) => {
    await page.goto(`http://127.0.0.1:${PORT}/#/play`);
    const connect = page.getByTestId("connect");
    await expect(connect).toContainText("Enter the access token that pooltrace serve printed");
    await expect(connect).toContainText("open the link it printed");
    await expect(page.getByTestId("connect-error")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Connect" })).toBeDisabled();
  });

  test("a wrong token typed in says which token to use", async ({ page }) => {
    await page.goto(`http://127.0.0.1:${PORT}/#/play`);
    await page.getByLabel("Access token").fill("not-the-token");
    await page.getByRole("button", { name: "Connect" }).click();
    await expect(page.getByTestId("connect-error")).toContainText(
      "Use the one pooltrace serve printed",
    );
  });
});
