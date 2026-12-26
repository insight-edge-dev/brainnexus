/**
 * Mission 45, the owner's journey F in a browser against the real API and database: look at the plan, see what a piece needs
 * before it starts, start it, credits are held, approved = used, rejected = given back, then the ledger, a simulated document
 * and the audit history; another client sees nothing of it, and a paused subscription starts nothing. Started by
 * apps/backend/src/brain_nexus/tests/test_m45_commercial_pages.py, which prepares two invented clients and checks the records
 * afterwards. Nothing is stood in for in the pages, nothing is sold, nothing outside this computer is called.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";

const J = JSON.parse(process.env.BN_JOURNEY_PAY ?? "{}") as { a: string; b: string };
const LONG = { timeout: 90_000 };

test.skip(!process.env.BN_JOURNEY_PAY, "started by test_m45_commercial_pages.py");
test.setTimeout(600_000);

async function as(browser: Browser, who: string): Promise<Page> {
  const url = process.env.BN_E2E_BASE_URL as string;
  const context = await browser.newContext({ baseURL: url, viewport: { width: 1366, height: 768 } });
  await context.addCookies([{ name: "bn_dev_principal", value: who, url }]);
  await context.route("**/*", (r) => (["127.0.0.1", "localhost"].includes(new URL(r.request().url()).hostname) ? r.continue() : r.abort()));
  return context.newPage();
}
const shot = (page: Page, name: string) => page.screenshot({ path: `test-results/real-pay-${name}.png`, fullPage: true });

/** The client's own page says so, read anew from the server. */
async function credits(page: Page, free: number, held: number, used: number) {
  const exactly = (n: number) => new RegExp(`(^|\\D)${n} credits`);
  await expect(async () => {
    await page.goto("/plan");
    await expect(page.getByTestId("credits-free")).toContainText(exactly(free), { timeout: 5_000 });
    await expect(page.getByTestId("credits-held")).toContainText(exactly(held), { timeout: 1_000 });
    await expect(page.getByTestId("credits-used")).toContainText(exactly(used), { timeout: 1_000 });
  }).toPass(LONG);
}

/** A piece started on the production page; the address of its content page. */
async function start(page: Page, topic: string, free: number): Promise<string> {
  await page.goto("/production");
  await page.getByTestId("production-pipeline").selectOption("whatsapp");
  await expect(page.getByTestId("piece-credits")).toContainText(`This piece holds 3 credits until it is finished; ${free} credits are free`);
  await page.getByTestId("production-topic").fill(topic);
  await page.getByTestId("production-submit").click();
  const run = page.getByTestId("production-latest").getByTestId("production-run");
  await expect(run).toHaveAttribute("data-status", "AWAITING_APPROVAL", LONG);
  return `/content/pr-${await run.getAttribute("data-run")}`;
}

test("from the plan to the audit history", async ({ browser }) => {
  const [owner, admin, maker, approver, other] = [await as(browser, "owner"), await as(browser, "admin"), await as(browser, "maker"), await as(browser, "approver"), await as(browser, "other")];

  await admin.goto("/plan");
  await expect(admin.getByTestId("no-subscription")).toBeVisible();

  await owner.goto(`/platform/commercial/clients/${J.a}`);
  await expect(owner.getByTestId("switched-off")).toBeVisible(); // selling is off, and the page says so
  await owner.getByTestId("sub-start").click();
  await owner.getByTestId("plan-dialog-plan_id").selectOption("m45pay-plan");
  await expect(owner.getByTestId("plan-dialog-facts")).toContainText("20 credits a month");
  await owner.getByTestId("plan-dialog-submit").click();
  await expect(owner.getByTestId("plan-dialog-reason-wrong")).toBeVisible(); // nothing without a reason
  await owner.getByTestId("plan-dialog-reason").fill("agreed for the journey");
  await owner.getByTestId("plan-dialog-submit").click();
  await expect(owner.getByTestId("plan-name")).toHaveText("Journey plan");

  await credits(admin, 20, 0, 0);
  await expect(admin.getByTestId("my-plan")).toContainText("Example"); // an example price never looks like a real one
  await shot(admin, "plan");

  // held while it waits, used when a person approved it
  const first = await start(maker, "Risk management basics for forex beginners", 20);
  await credits(admin, 17, 3, 0);
  await approver.goto(first);
  await approver.getByTestId("content-action-approve-button").click();
  await approver.getByTestId("confirm-submit").click();
  await expect(approver.getByTestId("content-action-done")).toContainText("Approved");
  await credits(admin, 17, 0, 3);

  // given back when a person rejected it
  const second = await start(maker, "Leverage limits for forex beginners", 17);
  await credits(admin, 14, 3, 3);
  await approver.goto(second);
  await approver.getByTestId("content-action-reject-button").click();
  await approver.getByTestId("content-reject-dialog-reason").fill("not the right subject");
  await approver.getByTestId("content-reject-dialog-submit").click();
  await expect(approver.getByTestId("content-action-done")).toBeVisible();
  await credits(admin, 17, 0, 3);
  await expect(admin.getByTestId("credit-entries-row")).toHaveCount(5); // the period, two pieces held, one used, one given back
  await shot(admin, "ledger");

  // the operator sees the same, issues the simulated document, and the costs of the client: no real order, so nothing is invented
  await owner.reload();
  await expect(owner.getByTestId("credit-holds-row")).toHaveCount(2);
  await expect(owner.getByTestId("client-credits")).toContainText("Given back");
  await owner.getByTestId("document-issue").click();
  await expect(owner.getByTestId("client-documents")).toContainText("issued");
  await shot(owner, "client");
  await owner.goto("/platform/commercial/costs");
  await expect(owner.getByTestId("cost-total")).toBeVisible();
  await admin.goto("/plan");
  await admin.getByTestId("document-open").click();
  await expect(admin.getByTestId("document-tax")).toContainText("no tax rate was decided");

  await admin.goto("/workspace?tab=audit");
  await admin.getByTestId("audit-action").fill("commercial.subscription_agreed");
  await admin.getByTestId("audit-apply").click();
  await expect(admin.getByTestId("audit-history-row")).toHaveCount(1);
  await expect(admin.getByTestId("audit-history-row")).toContainText("m45pay-owner");
  await shot(admin, "audit");

  // the maker works for one brand: the numbers of the client, no document and no price
  await maker.goto("/plan");
  await expect(maker.getByTestId("own-brands-only")).toBeVisible();
  await expect(maker.getByTestId("my-documents")).toHaveCount(0);
  await other.goto("/plan");
  await expect(other.getByTestId("no-subscription")).toBeVisible();
  await expect(other.locator("main")).not.toContainText("Journey plan");
  await other.goto(`/platform/commercial/clients/${J.a}`);
  await expect(other.getByTestId("client-subscription")).toHaveCount(0);

  // paused: nothing new starts, and the page says why before anybody presses the button
  await owner.goto(`/platform/commercial/clients/${J.a}`);
  await owner.getByTestId("sub-suspend").click();
  await owner.getByTestId("step-dialog-reason").fill("the journey ends here");
  await owner.getByTestId("step-dialog-submit").click();
  await expect(owner.getByTestId("sub-restore")).toBeVisible();
  await maker.goto("/production");
  await expect(maker.getByTestId("piece-credits")).toContainText("does not allow new work now");
  await maker.getByTestId("production-topic").fill("Position sizing in calm markets");
  await maker.getByTestId("production-submit").click();
  await expect(maker.getByTestId("production-start")).toContainText(/subscription/i);
  await credits(admin, 17, 0, 3);
  await expect(admin.getByTestId("plan-stopped")).toContainText("paused");
});
