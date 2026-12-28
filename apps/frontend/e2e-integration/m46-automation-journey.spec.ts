/**
 * Mission 46: one automation from the first button to the database, against the real pages, API and database. A person sets it
 * up, a second person approves it, the first one starts it by hand. The first run really fails, because the folder for the
 * pieces cannot be used; after the repair the person tries again, and the result waits for a second person. Started by
 * apps/backend/src/brain_nexus/tests/test_m46_automation_pages.py, which compares the database with what the pages said.
 * The free local parts only: nothing outside this computer is called.
 */
import { rmSync, writeFileSync } from "node:fs";
import { expect as soon, test, type Page } from "@playwright/test";

const J = JSON.parse(process.env.BN_JOURNEY ?? "{}") as { brand: string; blocked: string; seen: string };
const expect = soon.configure({ timeout: 20_000 });
const RUN = { timeout: 120_000 }; // a whole piece is made while the page waits
const NAME = "Bread school";

test.skip(!process.env.BN_JOURNEY, "started by test_m46_automation_pages.py");
test.describe.configure({ timeout: 420_000 });

/** Go on as another person; which person it is, only the server knows. */
async function as(page: Page, who: "editor" | "approver" | "neighbour", path: string) {
  const origin = new URL(process.env.BN_E2E_BASE_URL!).origin;
  const r = await page.request.post("/api/dev-principal", { data: { label: who }, headers: { origin } });
  expect(r.status()).toBe(200);
  await page.goto(path);
}
const shot = (page: Page, name: string) => page.screenshot({ path: `test-results/m46-automation-${name}.png`, fullPage: true });

test("an automation is set up, approved, started, fails, is tried again and waits for approval", async ({ page }) => {
  const outside: string[] = [];
  await page.route("**/*", (r) => {
    const { hostname, href } = new URL(r.request().url());
    if (["127.0.0.1", "localhost"].includes(hostname)) return r.continue();
    outside.push(href);
    return r.abort();
  });

  // 1) set up from a template, and checked
  await as(page, "editor", "/automations");
  const brand = page.getByTestId("auto-scope-brand");
  if (await brand.count()) await brand.selectOption(J.brand);
  await page.getByTestId("auto-create-open").click();
  await page.getByTestId("auto-template").filter({ hasText: /WhatsApp educational/i }).first().click();
  await page.getByTestId("auto-name").fill(NAME);
  await page.getByTestId("auto-topic").fill("Feed the starter");
  await page.getByTestId("auto-create-submit").click();
  await page.waitForURL(/\/automations\/[0-9a-f-]{36}/);
  const automation = /automations\/([0-9a-f-]{36})/.exec(page.url())![1];
  const home = `/automations/${automation}`;
  const version = page.locator('[data-testid="ver-row"][data-version="1"]');
  await version.getByTestId("ver-validate").click();
  await expect(version).toHaveAttribute("data-state", "VALIDATED");

  // 2) the author does not approve it, and nothing starts before the approval
  await expect(page.getByTestId("ver-approver-note")).toBeVisible();
  await expect(version.getByTestId("ver-approve")).toBeDisabled();
  await expect(page.getByTestId("auto-active")).toBeDisabled();
  await expect(page.getByTestId("run-manual")).toBeDisabled();
  await as(page, "approver", home);
  await version.getByTestId("ver-approve").click();
  await page.getByTestId("ver-approve-dialog-reason").fill("Read by a second person");
  await page.getByTestId("ver-approve-dialog-submit").click();
  await expect(version).toHaveAttribute("data-state", "APPROVED");
  await expect(page.getByTestId("run-manual")).toBeDisabled(); // who approves does not start it

  // 3) switched on and started by hand; a double click is one start
  await as(page, "editor", home);
  await page.getByTestId("auto-active").click();
  await page.getByTestId("confirm-submit").click();
  await expect(page.getByTestId("auto-detail")).toHaveAttribute("data-status", "active");
  await page.getByTestId("run-manual").dblclick();
  await expect(page.getByTestId("run-done")).toContainText("Failed", RUN);
  const rows = page.getByTestId("run-row");
  await expect(rows).toHaveCount(1);
  await expect(rows).toHaveAttribute("data-status", "failed");
  await expect(rows).toContainText("attempt 1");
  await expect(rows.getByTestId("run-failure")).toHaveAttribute("data-code", "EXECUTION_ERROR");
  const failed = (await rows.getAttribute("data-run"))!;
  await shot(page, "failed");
  await rows.getByTestId("run-link").click();
  await expect(page.getByTestId("run-detail")).toHaveAttribute("data-status", "failed");
  await expect(page.getByTestId("run-detail-failure")).toContainText("Retry records a new attempt");
  await page.getByTestId("run-piece").getByRole("link").click();
  await expect(page.getByTestId("content-detail")).toHaveAttribute("data-status", "failed"); // the piece says the same as its run

  // 4) the folder is repaired, and the person tries again; a double click is one attempt
  rmSync(J.blocked);
  await page.goto(home);
  await page.getByTestId("run-retry").dblclick();
  await expect(page.getByTestId("runs-done")).toContainText("(attempt 2)", RUN);
  await expect(rows).toHaveCount(2);
  const second = page.locator('[data-testid="run-row"][data-status="awaiting_approval"]');
  await expect(second).toHaveCount(1);
  await expect(second).toContainText("attempt 2");
  await expect(second.getByTestId("run-retry")).toHaveCount(0);
  const waiting = (await second.getAttribute("data-run"))!;
  expect(waiting).not.toBe(failed);

  // 5) somebody presses "Retry" at the failed run once more: it is the same second attempt
  await page.locator(`[data-run="${failed}"]`).getByTestId("run-retry").click();
  await expect(page.getByTestId("runs-done")).toContainText("Awaiting approval (attempt 2)", RUN);
  await page.reload();
  await expect(rows).toHaveCount(2);
  await shot(page, "waiting");

  // 6) the result waits for the second person; the page shows which decision
  await second.getByTestId("run-link").click();
  await expect(page.getByTestId("run-detail")).toHaveAttribute("data-status", "awaiting_approval");
  await expect(page.getByTestId("run-simulated")).toContainText("no real provider was used");
  const piece = ((await page.getByTestId("run-production-id").textContent()) ?? "").trim();
  const decision = (await page.getByTestId("run-approval-link").getAttribute("href"))!;
  await page.goto(decision);
  await expect(page.getByTestId("decision")).toHaveAttribute("data-state", "open");
  await as(page, "approver", decision);
  await expect(page.getByTestId("decision")).toHaveAttribute("data-state", "open");
  await shot(page, "decision");

  // 7) a person of the client's other brand finds nothing of it
  await as(page, "neighbour", home);
  await expect(page.getByTestId("not-found")).toBeVisible();

  expect(outside).toEqual([]);
  writeFileSync(J.seen, JSON.stringify({ automation, failed, waiting, piece, decision }));
});
