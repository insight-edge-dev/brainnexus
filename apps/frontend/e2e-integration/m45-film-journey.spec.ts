/**
 * Mission 45: a film from the idea to the approval in the pages, against the real API and database. A person of the client asks for
 * it, an editor accepts it as a simulated piece, both follow every step, an approver approves it in the rehearsal. The providers are
 * stand-ins: every page says TEST FIXTURE, nothing costs money and nothing can be approved for publication. Started by
 * apps/backend/src/brain_nexus/tests/test_m45_content_journey.py, which compares the pages with the records afterwards.
 */
import { writeFile } from "node:fs/promises";
import { expect, test, type Browser, type Page } from "@playwright/test";

const J = JSON.parse(process.env.BN_JOURNEY_FILM ?? "null") as { topic: string; pictures: string | null; out: string } | null;
// pictures are taken on a computer that does other work too: there the film may take longer to draw
const LONG = { timeout: J?.pictures ? 1_200_000 : 420_000 };
const PHASES = ["researching", "planning", "generating", "rendering", "quality_review", "awaiting_approval", "approved", "scheduled", "publishing", "published", "performance", "learning"];

// the films are H.264, which Playwright's own Chromium cannot decode: an installed browser plays them
test.use({ channel: process.env.BN_E2E_CHANNEL || undefined, launchOptions: { args: ["--autoplay-policy=no-user-gesture-required"] } });
test.skip(!J, "started by test_m45_content_journey.py only: it needs a throwaway API with stand-in providers");
test.setTimeout(J?.pictures ? 1_700_000 : 900_000);

async function as(browser: Browser, who: string): Promise<Page> {
  const url = process.env.BN_E2E_BASE_URL as string;
  const context = await browser.newContext({ baseURL: url, viewport: { width: 1440, height: 900 } });
  await context.addCookies([{ name: "bn_dev_principal", value: who, url }]);
  return context.newPage();
}

/** The page as it is once every part has loaded, on a desk and on a phone. On neither may it be wider than the screen. */
async function shot(page: Page, name: string) {
  for (const [width, height] of [[390, 844], [1440, 900]]) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(250);
    await expect(page.getByTestId("loading-state"), `${name} at ${width}: still loading`).toHaveCount(0, { timeout: 60_000 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${name} at ${width}`).toBeLessThanOrEqual(0);
    if (J?.pictures) await page.screenshot({ path: `${J.pictures}/${name}-${width}.png`, fullPage: true });
  }
}
/** Every film and every sound of the piece really plays where the page shows it, and a jump in it keeps playing. */
async function plays(page: Page): Promise<void> {
  const rows = page.getByTestId("content-asset");
  let heard = 0;
  for (let i = 0; i < (await rows.count()); i++) {
    const kind = await rows.nth(i).getAttribute("data-kind");
    const view = rows.nth(i).getByTestId("content-asset-view");
    if ((kind !== "video" && kind !== "audio") || !(await view.count())) continue;
    await view.click();
    const sha = await rows.nth(i).getAttribute("data-sha");
    const player = page.getByTestId("content-preview").getByTestId(`content-preview-${kind}`);
    await expect(player).toHaveAttribute("src", new RegExp(`/media/${sha}/preview`));
    await expect.poll(() => player.evaluate((e: HTMLMediaElement) => e.readyState), { message: `${kind} ${sha}`, timeout: 30_000 }).toBeGreaterThanOrEqual(1);
    const time = () => player.evaluate((e: HTMLMediaElement) => e.currentTime);
    await player.evaluate((e: HTMLMediaElement) => e.play());
    await expect.poll(time, { timeout: 30_000 }).toBeGreaterThan(0.2);
    const half = await player.evaluate((e: HTMLMediaElement) => (e.currentTime = e.duration / 2));
    await expect.poll(time, { timeout: 30_000 }).toBeGreaterThan(half);
    await player.evaluate((e: HTMLMediaElement) => e.pause());
    heard += 1;
  }
  expect(heard).toBeGreaterThanOrEqual(2); // the film and its voice
  await expect(page.getByTestId("viewer-broken")).toHaveCount(0);
}
const tab = async (page: Page, key: string) => {
  await page.getByTestId(`content-tab-${key}`).click();
  return page.getByTestId(`content-panel-${key}`);
};
/** What the page says about one step of the piece: how it stands, and what it waits for. */
async function says(page: Page, phase: string): Promise<{ state: string; note: string }> {
  const step = page.locator(`[data-testid="lifecycle-phase"][data-phase="${phase}"]`);
  await step.getByRole("button").click();
  const box = page.getByTestId("lifecycle-detail");
  await expect(box).toHaveAttribute("data-phase", phase);
  const note = box.getByTestId("lifecycle-note");
  return { state: (await step.getAttribute("data-state")) ?? "", note: (await note.count()) ? await note.innerText() : "" };
}

test("a film from the idea to the approval", async ({ browser }) => {
  if (!J) return;
  const [asker, maker, approver] = [await as(browser, "asker"), await as(browser, "maker"), await as(browser, "approver")];

  // the idea, in the words of the person who has it
  await asker.goto("/content/requests");
  await asker.getByTestId("request-topic").fill(J.topic);
  await asker.getByTestId("request-format").selectOption("shorts");
  await asker.getByTestId("request-language").selectOption("en");
  await asker.getByTestId("request-details").fill("For people who begin. Calm words, please.");
  await shot(asker, "01-idea");
  await asker.getByTestId("request-submit").click();
  await expect(asker.getByTestId("request-form-done")).toBeVisible();
  await asker.getByTestId("request-progress").locator("summary").click();
  for (const p of PHASES) expect((await says(asker, p)).note, p).toMatch(/^waits /);
  await shot(asker, "02-asked");

  await maker.goto("/content/requests");
  await maker.getByTestId("request-accept").click();
  await maker.getByTestId("confirm-submit").click();
  await maker.getByRole("link", { name: "Open the content" }).click();
  await expect(maker.getByTestId("content-detail")).toBeVisible({ timeout: 60_000 });
  // while it is made: every step says what it is doing or what it waits for
  let open = 0;
  for (const p of PHASES) {
    const now = await says(maker, p);
    if (!["current", "not_started"].includes(now.state)) continue;
    open += 1;
    expect(now.note, p).not.toBe("");
  }
  expect(open).toBeGreaterThan(4);
  await shot(maker, "03-being-made");
  await maker.getByTestId("content-link-execution").click();
  await expect(maker.getByTestId("execution")).toBeVisible();
  await expect(maker.getByTestId("ex-now")).toContainText("Simulated providers only");
  await shot(maker, "04-orders");
  await maker.goBack();

  const status = maker.getByTestId("content-status-badge");
  await expect(async () => {
    const now = await status.getAttribute("data-status");
    if (["failed", "held", "cancelled"].includes(now ?? "")) throw new Error(`stopped: ${now} ${await maker.getByTestId("content-status-reason").textContent()}`);
    expect(now).toBe("awaiting_approval");
  }).toPass(LONG);
  const address = new URL(maker.url()).pathname;

  // the finished film: marked as made by stand-ins, with its pictures, its voice and its scenes
  await expect(maker.getByTestId("content-status")).toContainText("TEST FIXTURE");
  const files = await maker.getByTestId("content-asset").evaluateAll((all) => all.map((x) => x.getAttribute("data-kind")));
  expect(files).toEqual(expect.arrayContaining(["video", "image", "audio"]));
  await expect(maker.getByTestId("storyboard")).toBeVisible(); // the page was open all the time: it reads again when the film is there
  await shot(maker, "05-film");
  if (process.env.BN_E2E_CHANNEL) await plays(maker);
  const script = await tab(maker, "script");
  await expect(script.getByTestId("content-script-text")).not.toBeEmpty();
  await expect(script).toContainText("test output");
  await shot(maker, "06-script");
  const sources = await tab(maker, "sources");
  const table = sources.getByTestId("content-sources-table");
  await expect(table).toBeVisible();
  await expect(table).not.toContainText("source not reported");
  const named = await table.locator("tbody tr").evaluateAll((all) => all.map((r) => { const c = r.querySelector("td, th"); return ((c?.querySelector(":scope > div") ?? c)?.childNodes[0]?.textContent ?? "").trim(); }));
  await shot(maker, "07-sources");
  await expect((await tab(maker, "quality")).getByTestId("content-quality")).toBeVisible();
  await shot(maker, "08-check");
  const passport = await tab(maker, "passport");
  await expect(passport.getByTestId("passport-checks").or(passport.getByRole("alert"))).toBeVisible({ timeout: 30_000 });
  await expect(passport.getByTestId("passport-checks"), await passport.innerText()).toBeVisible();
  await shot(maker, "09-passport");

  // what each agent was given: the Context Passports of the same run
  await (await tab(maker, "sources")).getByTestId("content-sources-passport").click();
  await expect(maker.getByTestId("passports").getByTestId("passport").first()).toBeVisible({ timeout: 30_000 });
  await expect(maker.getByTestId("why-panel").getByRole("heading").first()).toContainText(`Topic: ${J.topic}`);
  const passports = await maker.getByTestId("passport").count();
  const given = ((await maker.getByTestId("passports").textContent()) ?? "").trim();
  await maker.getByTestId("passport").first().locator("summary").click();
  await shot(maker, "10-what-each-agent-was-given");

  // the approval by another person, in the rehearsal only
  await approver.goto(address);
  await approver.getByTestId("content-action-approve-button").click();
  await expect(approver.getByTestId("content-approve-publication")).toBeDisabled();
  await expect(approver.getByTestId("content-approve-publication-why")).toContainText("Not possible");
  await shot(approver, "11-approve");
  await approver.getByTestId("confirm-submit").click();
  await expect(approver.getByTestId("content-action-done")).toContainText("Approved in the rehearsal", { timeout: 60_000 });
  await approver.reload();
  await expect(approver.getByTestId("content-status-badge")).toHaveAttribute("data-status", /^(approved|scheduled)$/);
  expect((await says(approver, "publishing")).note).not.toBe("");
  await shot(approver, "12-approved");

  await asker.goto("/content/requests");
  await expect(asker.getByTestId("request-content")).toContainText(/approved|scheduled/i);
  await shot(asker, "13-the-person-who-asked");
  await writeFile(J.out, JSON.stringify({ address, files, sources: named, passports, given }));
});
