/**
 * Mission 46: the client's administrator starts an approved automation by hand. That account works for the whole client, so the
 * request only puts the run into the queue; the background worker of the brand carries it out. Here that is a real worker on a
 * real Temporal. The first run fails because the folder for the pieces cannot be used; after the repair the administrator tries
 * again, and the result waits for a decision. Started by test_m46_automation_pages.py, which reads the database afterwards.
 */
import { rmSync, writeFileSync } from "node:fs";
import { expect as soon, test, type Page } from "@playwright/test";

const J = JSON.parse(process.env.BN_JOURNEY ?? "{}") as { automation: string; blocked: string; seen: string };
const expect = soon.configure({ timeout: 20_000 });

test.skip(!process.env.BN_JOURNEY, "started by test_m46_automation_pages.py");
test.describe.configure({ timeout: 480_000 });

/** The page is looked at again and again until the worker has got that far. */
async function until(page: Page, status: string, runs: number) {
  await expect(async () => {
    await page.reload();
    await expect(page.getByTestId("run-row")).toHaveCount(runs, { timeout: 8_000 });
    await expect(page.locator(`[data-testid="run-row"][data-status="${status}"]`)).toHaveCount(1, { timeout: 2_000 });
  }).toPass({ timeout: 180_000, intervals: [2_000] });
  return page.locator(`[data-testid="run-row"][data-status="${status}"]`);
}

test("the client's administrator starts a run, the worker carries it out, and a failed one is tried again", async ({ page }) => {
  const origin = new URL(process.env.BN_E2E_BASE_URL!).origin;
  expect((await page.request.post("/api/dev-principal", { data: { label: "owner" }, headers: { origin } })).status()).toBe(200);
  await page.goto(`/automations/${J.automation}`);

  await page.getByTestId("run-manual").dblclick();
  await expect(page.getByTestId("run-done")).toContainText("recorded with status Queued");
  const failedRow = await until(page, "failed", 1);
  await expect(failedRow.getByTestId("run-failure")).toHaveAttribute("data-code", "EXECUTION_ERROR");
  const failed = (await failedRow.getAttribute("data-run"))!;

  rmSync(J.blocked);
  await failedRow.getByTestId("run-retry").dblclick();
  await expect(page.getByTestId("runs-done")).toContainText("(attempt 2)");
  const ready = await until(page, "awaiting_approval", 2);
  await expect(ready).toContainText("attempt 2");
  const waiting = (await ready.getAttribute("data-run"))!;
  await page.screenshot({ path: "test-results/m46-automation-worker.png", fullPage: true });
  await ready.getByTestId("run-link").click();
  await expect(page.getByTestId("run-detail")).toHaveAttribute("data-status", "awaiting_approval");
  await expect(page.getByTestId("run-simulated")).toContainText("no real provider was used");
  writeFileSync(J.seen, JSON.stringify({ failed, waiting }));
});
