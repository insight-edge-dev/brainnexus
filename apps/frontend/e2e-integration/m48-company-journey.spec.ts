/**
 * Mission 48 (PROPOSED ADR-0089): the company screens against the real pages, API, database and reader. Started by
 * apps/backend/src/brain_nexus/tests/test_m48_company_pages.py, which compares the database with what the pages said.
 * The websites are invented and answer from memory: nothing outside this computer is called.
 */
import { expect as soon, test, type Page } from "@playwright/test";

const J = JSON.parse(process.env.BN_JOURNEY ?? "{}") as { tenant: string; brand: string; node: string; own: string; rival: string; question: string };
const expect = soon.configure({ timeout: 20_000 });
const course = (n: number) => `Harbour School launched its course number ${n} on 4 March ${2010 + n} for people who learn about risk.`;

test.skip(!process.env.BN_JOURNEY, "started by test_m48_company_pages.py");
test.describe.configure({ mode: "serial", timeout: 240_000 });

/** Go on as another person; which person it is, only the server knows. */
async function as(page: Page, who: "editor" | "admin" | "viewer" | "other" | "owner", screen = "") {
  const r = await page.request.post("/api/dev-principal", { data: { label: who }, headers: { origin: new URL(process.env.BN_E2E_BASE_URL!).origin } });
  expect(r.status()).toBe(200);
  await go(page, screen);
}
const go = (page: Page, screen: string) => page.goto(`/intelligence/company${screen && `/${screen}`}?tenant=${J.tenant}&brand=${J.brand}`);
const shot = (page: Page, name: string) => page.screenshot({ path: `test-results/m48-company-${name}.png`, fullPage: true });

async function ask(page: Page) {
  await go(page, "ask");
  await page.getByTestId("ask-text").fill(J.question);
  await page.getByTestId("ask-send").click();
  await expect(page.getByTestId("answer")).toBeVisible();
}

test("a person says what to research and from when", async ({ page }) => {
  await as(page, "editor");
  await expect(page.getByTestId("company-no-profile")).toBeVisible();
  await expect(page.getByTestId("company-off")).toBeVisible(); // this installation does not collect by itself, and the page says it
  await go(page, "configuration");
  await page.getByTestId("profile-website").fill(`https://${J.own}/`);
  await page.getByTestId("profile-names").fill("Harbour School");
  await page.getByTestId("profile-competitors").fill("Riverbank Academy");
  await page.getByTestId("profile-topics").fill("risk");
  await page.getByTestId("profile-node").selectOption(J.node);
  await page.getByTestId("profile-history_from").fill("2018-01-01");
  await page.getByTestId("profile-save").click();
  await expect(page.getByTestId("profile-done")).toContainText("Saved.");
  await go(page, "range");
  await expect(page.getByTestId("profile-history_from")).toHaveValue("2018-01-01");
  await page.getByTestId("profile-part").selectOption("year");
  await page.getByTestId("profile-save").click();
  await expect(page.getByTestId("profile-done")).toContainText("Saved. Changed:");
});

test("an address is proposed by one person and approved by another one", async ({ page }) => {
  await as(page, "editor", "discovery");
  await page.getByTestId("from-profile").click();
  await expect(page.getByTestId("sources-done")).toContainText("added from the profile");
  const own = page.getByTestId("source").filter({ hasText: J.own });
  await expect(own).toContainText("another person decides");
  await expect(own.getByTestId("source-approve")).toHaveCount(0);
  await page.getByTestId("propose").locator("summary").click();
  await page.getByTestId("propose-url").fill(`https://${J.rival}/`);
  await page.getByTestId("propose-category").selectOption("competitor");
  await page.getByTestId("propose-competitor").fill("Riverbank Academy");
  await page.getByTestId("propose-send").click();
  await expect(page.getByTestId("source").filter({ hasText: J.rival })).toBeVisible();

  await as(page, "admin", "sources");
  await own.getByTestId("source-approve").click();
  await page.getByTestId("approve-terms").fill(`https://${J.own}/terms`);
  await page.getByTestId("approve-read").check();
  await page.getByTestId("approve-basis").selectOption("own_property");
  await page.getByTestId("approve-ai").selectOption("allowed");
  await page.getByTestId("approve-full").check();
  await page.getByLabel("Seconds between two pages").fill("0");
  await shot(page, "approve");
  await page.getByRole("button", { name: "Approve this source" }).click();
  await expect(own).toHaveAttribute("data-state", "approved");
  await expect(page.getByTestId("source").filter({ hasText: J.rival })).toHaveAttribute("data-state", "candidate");
});

test("a history is started, paused, gone on with, and seen to its end without loading the page again", async ({ page }) => {
  await as(page, "editor", "backfill");
  await expect(page.getByTestId("backfill-from")).toHaveValue("2018-01-01");
  await page.getByTestId("backfill-start").click();
  await expect(page.getByTestId("work-done")).toContainText("The history has started with");
  const work = page.getByTestId("work");
  await work.getByTestId("work-pause").click();
  await page.getByTestId("work-dialog-reason").fill("we look first");
  await page.getByTestId("work-dialog-submit").click();
  await expect(work).toHaveAttribute("data-state", "paused");
  await expect(work).toContainText("we look first");
  await work.getByTestId("work-go-on").click();
  await page.getByTestId("work-dialog-reason").fill("all is well");
  await page.getByTestId("work-dialog-submit").click();
  await expect(work).toHaveAttribute("data-state", "running");
  await go(page, "progress");
  await expect(work.getByTestId("work-parts")).toContainText(/^\d+ of \d+ parts have ended/);
  await expect(work).toHaveAttribute("data-state", "done", { timeout: 120_000 }); // the page reads it again by itself
  await expect(work.getByTestId("work-parts")).toHaveText(/^(\d+) of \1 parts have ended$/);
  await shot(page, "progress");

  await go(page, "library");
  await page.getByTestId("company-search").fill("in 2020");
  await page.keyboard.press("Enter");
  await page.getByTestId("page-open").first().click();
  await expect(page.getByTestId("page-text")).toContainText("course number 10");
  await shot(page, "page");
  await go(page, "coverage");
  await expect(page.getByTestId("coverage-count")).toContainText("approved source");
  await expect(page.locator("main")).not.toContainText("100%");
});

test("exactly the ticked statements are approved, and only then a question is answered, with its source", async ({ page }) => {
  await as(page, "editor");
  await ask(page);
  await expect(page.getByTestId("answer")).toContainText("No approved statement answers this");
  await expect(page.getByTestId("gap")).toContainText(J.question);

  await as(page, "admin", "review");
  await page.getByTestId("company-search").fill("course number");
  await page.keyboard.press("Enter");
  for (const n of [10, 11]) await page.getByRole("checkbox", { name: `Choose: ${course(n)}` }).check();
  await expect(page.getByTestId("review-chosen")).toContainText("2 statements chosen");
  await page.getByTestId("review-approve").click();
  await expect(page.getByTestId("review-dialog-list").getByRole("listitem")).toHaveCount(2);
  await shot(page, "review");
  await page.getByRole("button", { name: "Approve these" }).click();
  await expect(page.getByTestId("review-done")).toContainText("2 statements were approved");
  await expect(page.getByRole("checkbox", { name: `Choose: ${course(12)}` })).toBeVisible(); // the others still wait

  await as(page, "editor");
  await ask(page);
  const cited = page.getByTestId("citation").filter({ hasText: course(10) });
  await expect(cited.getByRole("link")).toHaveAttribute("href", `https://${J.own}/news/2020/03/04/story-2020.html`);
  await expect(cited.getByRole("link")).toHaveAttribute("rel", "noopener noreferrer");
  await expect(page.getByTestId("gap")).toHaveCount(0);
  await shot(page, "answer");
});

test("a statement that is taken back is gone from the answers at once", async ({ page }) => {
  await as(page, "admin", "facts");
  await page.getByRole("button", { name: `Take back: ${course(10)}` }).click();
  await page.getByTestId("revoke-dialog-reason").fill("the day was wrong");
  await page.getByTestId("revoke-dialog-submit").click();
  await expect(page.getByTestId("facts-done")).toContainText("taken back");
  await ask(page);
  await expect(page.getByTestId("answer")).not.toContainText("course number 10 on");
  await go(page, "history");
  await expect(page.locator("main")).toContainText("the day was wrong");
});

test("a chosen subject waits in the topic queue for another person", async ({ page }) => {
  await as(page, "editor", "planning");
  const idea = page.getByTestId("idea").first();
  await idea.getByRole("checkbox").check();
  await page.getByTestId("ideas-send").click();
  await expect(page.getByTestId("ideas-done")).toContainText("1 subject waits in the queue for another person.");
  await expect(page.locator('[data-testid="idea"][data-known="in_the_queue"]')).toHaveCount(1);
  await shot(page, "planning");
});

test("a read-only account reads and changes nothing; a user of another client sees nothing of it and is refused; the team sees it", async ({ page }) => {
  const at = `/api/sandbox/clients/${J.tenant}/brands/${J.brand}/company-intelligence`;
  await as(page, "viewer", "facts");
  await expect(page.getByTestId("fact-row").filter({ hasText: course(11) })).toBeVisible();
  await expect(page.getByTestId("fact-revoke")).toHaveCount(0);
  await go(page, "backfill");
  await expect(page.getByTestId("looks-only")).toBeVisible();
  await expect(page.getByTestId("backfill-start")).toHaveCount(0);

  await as(page, "other", "facts"); // the address names the brand of the first client
  await expect(page.locator("main")).toBeVisible();
  await expect(page.getByTestId("company-no-profile").or(page.getByTestId("access-denied"))).toBeVisible();
  await expect(page.getByText("Harbour School")).toHaveCount(0);
  for (const path of ["status", "statements", "pages", "sources", "history"]) expect((await page.request.get(`${at}/${path}`)).status(), path).toBe(403);
  const origin = new URL(process.env.BN_E2E_BASE_URL!).origin;
  expect((await page.request.post(`${at}/work`, { data: { kind: "history" }, headers: { origin, "Idempotency-Key": "other-client-1" } })).status()).toBe(403);

  await as(page, "owner");
  await page.goto(`/intelligence/company/facts?tenant=${J.tenant}&brand=${J.brand}`);
  await expect(page.getByTestId("fact-row").filter({ hasText: course(11) })).toBeVisible();
});
