/**
 * Mission 45, the owner's journey C in a browser against the real API: a person asks for a piece, an editor has it made for
 * the confirmed highest cost, everybody sees it, an approver sends it back with words, the editor makes the next version and
 * the approver approves it. Started by apps/backend/src/brain_nexus/tests/test_m45_content_journey.py, which runs the API on
 * a throwaway database with stand-in providers (no key, no money) and checks the records afterwards.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";

const CODE = process.env.BN_JOURNEY_CODE ?? "";
const TOPIC = "Risk per trade for forex beginners";
const FEEDBACK = "The headline is too long.";
const LONG = { timeout: 240_000 };

test.skip(!CODE, "started by test_m45_content_journey.py only: it needs a throwaway API with stand-in providers");
test.setTimeout(900_000);

async function as(browser: Browser, who: string): Promise<Page> {
  const url = process.env.BN_E2E_BASE_URL as string;
  const context = await browser.newContext({ baseURL: url, viewport: { width: 1366, height: 768 } });
  await context.addCookies([{ name: "bn_dev_principal", value: who, url }]);
  return context.newPage();
}

const status = (page: Page) => page.getByTestId("content-status-badge");
/** The page follows the work by itself; nothing is reloaded. */
const reaches = (page: Page, s: string, version: number) =>
  expect(async () => {
    const now = await status(page).getAttribute("data-status");
    if (["failed", "held", "cancelled"].includes(now ?? "")) throw new Error(`stopped: ${now} ${await page.getByTestId("content-status-reason").textContent()}`);
    expect([now, await page.getByTestId("content-detail").getAttribute("data-version")]).toEqual([s, String(version)]);
  }).toPass(LONG);
const pictureIsShown = (page: Page) =>
  expect(async () => {
    const widths = await page.getByTestId("content-preview").locator("img").evaluateAll((all) => all.map((i) => (i as HTMLImageElement).naturalWidth));
    expect(Math.max(0, ...widths)).toBeGreaterThan(200);
  }).toPass({ timeout: 30_000 });

test("from the request to the approved second version", async ({ browser }) => {
  const [asker, maker, approver] = [await as(browser, "asker"), await as(browser, "maker"), await as(browser, "approver")];

  await asker.goto("/content/requests");
  await asker.getByTestId("request-topic").fill(TOPIC);
  await asker.getByTestId("request-format").selectOption("static");
  await asker.getByTestId("request-language").selectOption("en");
  await asker.getByTestId("request-details").fill("Please keep it short.");
  await asker.getByTestId("request-submit").click();
  await expect(asker.getByTestId("request-form-done")).toBeVisible();
  await expect(asker.getByTestId("request-accept")).toHaveCount(0); // asking is no right to spend

  await maker.goto("/content/requests");
  await maker.getByTestId("request-real").locator("summary").click();
  await maker.getByTestId("real-look").click();
  await expect(maker.getByTestId("real-most")).toContainText("USD");
  await maker.getByTestId("real-start").click();
  await expect(maker.getByTestId("real-confirm-yes")).toBeDisabled();
  await maker.getByTestId("real-code").fill(CODE);
  await maker.getByTestId("real-confirm-yes").click();
  await maker.getByRole("link", { name: "Open the content" }).click();
  await reaches(maker, "awaiting_approval", 1);
  await pictureIsShown(maker);
  const address = new URL(maker.url()).pathname;
  await expect(maker.getByTestId("content-action-approve")).toHaveAttribute("data-allowed", "false"); // nobody approves their own piece

  await approver.goto(address);
  await reaches(approver, "awaiting_approval", 1);
  await pictureIsShown(approver);
  await approver.getByTestId("content-action-revision-button").click();
  await approver.getByTestId("content-revision-dialog-reason").fill(FEEDBACK);
  await approver.getByTestId("content-revision-dialog-submit").click();
  await expect(approver.getByTestId("content-action-done")).toContainText("Revision requested");

  await maker.reload();
  await expect(status(maker)).toHaveAttribute("data-status", "revision_required");
  await maker.getByTestId("content-action-regenerate-button").click();
  await maker.getByTestId("confirm-submit").click();
  await reaches(maker, "awaiting_approval", 2);
  await pictureIsShown(maker);

  await approver.reload();
  await approver.getByTestId("content-action-approve-button").click();
  await approver.getByTestId("confirm-submit").click();
  await expect(approver.getByTestId("content-action-done")).toContainText("Approved");
  await approver.reload();
  await expect(approver.getByTestId("content-detail")).toHaveAttribute("data-version", "2");
  await expect(status(approver)).toHaveAttribute("data-status", /^(approved|scheduled)$/);

  // the person who asked finds the finished piece where they asked for it, and in the overview of all pieces
  await asker.goto("/content/requests");
  await expect(asker.getByTestId("request-content")).toContainText(/approved|scheduled/i);
  await asker.goto("/content?view=grid");
  await expect(asker.getByTestId("content-center")).toContainText(TOPIC);
});
