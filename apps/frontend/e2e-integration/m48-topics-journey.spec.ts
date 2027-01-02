/**
 * Mission 48 (B-18): the topic queue against the real pages, API and database. One person adds subjects, a second one approves one of them, a start takes exactly
 * that one, and the next start makes nothing because none is approved. Started by apps/backend/src/brain_nexus/tests/test_m48_topic_pages.py, which
 * compares the database with what the pages said. The free local parts only: nothing outside this computer is called.
 */
import { expect as soon, test, type Page } from "@playwright/test";

const J = JSON.parse(process.env.BN_JOURNEY ?? "{}") as { automation: string };
const expect = soon.configure({ timeout: 20_000 });

test.skip(!process.env.BN_JOURNEY, "started by test_m48_topic_pages.py");
test.describe.configure({ timeout: 300_000 });

/** Go on as another person; which person it is, only the server knows. */
async function as(page: Page, who: "editor" | "approver") {
  const r = await page.request.post("/api/dev-principal", { data: { label: who }, headers: { origin: new URL(process.env.BN_E2E_BASE_URL!).origin } });
  expect(r.status()).toBe(200);
  await page.goto(`/automations/${J.automation}`);
}

test("subjects are added, one is approved by a second person, a start takes it, and then nothing is made", async ({ page }) => {
  await as(page, "editor");
  const row = (name: string) => page.getByTestId("topics-row").filter({ hasText: name });
  await page.getByTestId("topics-new").click();
  await page.getByTestId("topics-lines").fill("Feed the starter\nBread dough hydration\nFeeding the starter");
  await page.getByTestId("topics-reason").fill("the readers asked");
  await page.getByTestId("topics-submit").click();
  await expect(page.getByTestId("topics-done")).toContainText("2 subjects were added");
  await expect(page.getByTestId("topics-left-out")).toContainText("in the queue already");
  await expect(row("Bread dough hydration").getByTestId("topics-approve")).toBeDisabled(); // not the person who added it
  await row("Bread dough hydration").getByTestId("topics-up").click();
  await expect(page.getByTestId("topics-row").first()).toContainText("Bread dough hydration");
  await page.getByTestId("topics-level-from").fill("1");
  await page.getByTestId("topics-level-to").fill("3");
  await page.getByTestId("topics-level-save").click();
  await expect(page.getByTestId("topics-level")).toContainText("Below 1 the program looks for new ones.");

  await as(page, "approver");
  await expect(page.getByTestId("topics-new")).toBeDisabled(); // who approves does not add
  await row("Bread dough hydration").getByTestId("topics-pick").check();
  await page.getByTestId("topics-approve-picked").click();
  await page.getByTestId("topics-dialog-reason").fill("a good one");
  await page.getByTestId("topics-dialog-submit").click();
  await expect(page.getByTestId("topics-done")).toContainText("1 subject was approved");

  await as(page, "editor");
  await page.getByTestId("run-manual").click();
  await expect(page.getByTestId("run-row").first()).toContainText(/approval/i, { timeout: 120_000 });
  await page.reload();
  await page.getByTestId("topics-tab-used").click();
  await expect(row("Bread dough hydration")).toHaveAttribute("data-state", "used");
  await expect(row("Bread dough hydration").getByTestId("topics-run")).toBeVisible();
  await page.getByTestId("run-manual").click();
  await expect(page.locator('[role="alert"]').filter({ hasText: "No approved subject is left" })).toBeVisible();
  await page.screenshot({ path: "test-results/m48-topics.png", fullPage: true });
});
