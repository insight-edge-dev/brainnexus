/**
 * Mission 45: the two acceptance journeys against the real API, with real sign-in and an empty installation.
 *  1. The Super Admin sets up a client with its brands and rules, invites its people and hands over knowledge; the client's people
 *     order, review, approve and schedule (a platform administrator reads a client's content and never decides about it); the
 *     Super Admin sees the result and the entry in the history. The same order is made before and after the upload.
 *  2. The client's person signs in, sees one brand, orders, sees the result, gives feedback and finds nothing of the operator.
 * Started by apps/backend/src/brain_nexus/tests/test_m45_acceptance_journey.py, which checks the records afterwards.
 */
import { expect as soon, test, type Browser, type Locator, type Page } from "@playwright/test";

const expect = soon.configure({ timeout: 20_000 });
test.skip(process.env.BN_ACCEPTANCE !== "1", "started by test_m45_acceptance_journey.py only: it needs a throwaway API");
test.describe.configure({ mode: "serial" });

const [CLIENT, OTHER] = [process.env.BN_ACC_CLIENT ?? "", process.env.BN_ACC_OTHER ?? ""];
const [ONE, TWO] = [`${CLIENT}-one`, `${CLIENT}-two`];
const [BAKERY, CAFE, GYM] = ["Harbour Bakery", "Mill Street Cafe", "Quarry Gym"];
const TITLE = "Cold rest for rye bread dough";
const FACT = "Rest the rye bread dough nine hours in the cold at five degrees and shape the loaves first.";
const SHOTS = process.env.BN_JOURNEY_SHOTS;
const people: Record<string, Page> = {};
const problems: string[] = [];
const local = (u: string) => ["127.0.0.1", "localhost"].includes(new URL(u).hostname);
let piece = "";
let dailyPiece = "";

const step = async (name: string, body: () => Promise<void>) => {
  const from = Date.now();
  await test.step(name, body);
  console.log(`done: ${name} (${Math.round((Date.now() - from) / 1000)} s)`);
};

/** A person with a browser of their own. Nothing outside this computer is ever called. */
async function person(browser: Browser, who: string): Promise<Page> {
  const context = await browser.newContext({ baseURL: process.env.BN_E2E_BASE_URL, viewport: { width: 1440, height: 900 } });
  context.setDefaultTimeout(30_000); // what is missing is said at once, not at the end
  await context.route((u) => /^https?:$/.test(u.protocol) && !local(u.href), (r) => (problems.push(`outside: ${r.request().url()}`), r.abort()));
  const page = await context.newPage();
  page.on("pageerror", (e) => problems.push(`${who}: ${String(e)}`));
  page.on("response", (r) => r.status() >= 500 && problems.push(`${who}: ${r.status()} ${new URL(r.url()).pathname}`));
  return (people[who] = page);
}

test.afterEach(async ({}, info) => {
  if (info.status === info.expectedStatus) return;
  console.log(`problems: ${JSON.stringify(problems)}`);
  for (const [who, p] of Object.entries(people)) {
    const seen = await p.locator("main").first().innerText({ timeout: 3_000 }).catch(() => "nothing");
    console.log(`--- ${who} at ${p.url().replace(/token=[^&]+/, "token=…")}\n${seen.replace(/\n\s*\n+/g, "\n").slice(0, 2600)}`);
  }
});

const shot = async (page: Page, name: string) => void (SHOTS && (await page.screenshot({ path: `${SHOTS}/acceptance-${name}.png`, fullPage: true })));
/** Opens a page and waits until it has its data: a program types faster than a page gets ready, a person does not. */
const open = async (page: Page, url: string) => {
  await page.goto(url);
  await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => undefined); // some pages keep asking
};
/** The page of the identity provider: the person chooses their account there, not here. */
const atProvider = (page: Page, who: string) => page.locator(`a[data-user="${who}"]`).click();
const reason = async (page: Page, dialog: string, text: string) => {
  await page.getByTestId(`${dialog}-reason`).fill(text);
  await page.getByTestId(`${dialog}-submit`).click();
};
const optionWith = async (select: Locator, text: RegExp) => {
  const option = select.locator("option").filter({ hasText: text }).first();
  await expect(option).toBeAttached();
  await select.selectOption(await option.getAttribute("value"));
};
/** The interface of the product, as the signed-in person, from the address of the pages. */
async function call(page: Page, method: string, path: string, data?: unknown) {
  const r = await page.request.fetch(`/api/sandbox/${path}`, { method, data, headers: { origin: new URL(page.url()).origin, "idempotency-key": crypto.randomUUID() } });
  return { status: r.status(), body: await r.json() };
}
/** What a worker makes arrives by itself; the page is opened again until it is there. */
async function arrives(page: Page, url: string, seen: () => Promise<void>, seconds = 240) {
  const end = Date.now() + seconds * 1_000;
  for (;;) {
    await open(page, url);
    const missing = await seen().then(() => null, (e: Error) => e);
    if (!missing) return;
    const stopped = page.locator('[data-testid="content-detail"][data-status="held"], [data-testid="content-detail"][data-status="failed"]');
    if (await stopped.count()) throw new Error(`the piece stopped: ${await page.getByTestId("content-status-reason").innerText()}`);
    if (Date.now() > end) throw missing;
    await page.waitForTimeout(3_000);
  }
}
/** Presses, and waits for the answer of the server: whoever leaves the page earlier might take the call back. */
async function sent(page: Page, path: RegExp, press: () => Promise<void>) {
  const answer = page.waitForResponse((r) => r.request().method() === "POST" && path.test(new URL(r.url()).pathname), { timeout: 120_000 });
  await press();
  const r = await answer;
  expect(r.status(), `${path}: ${await r.text().catch(() => "")}`).toBeLessThan(300);
}
const inState = (page: Page, status: string) => () => expect(page.getByTestId("content-detail")).toHaveAttribute("data-status", status, { timeout: 8_000 });
const textOf = async (page: Page) => {
  await page.getByTestId("content-tab-script").click();
  return page.getByTestId("content-script-text").innerText();
};
const mayNotApprove = (page: Page) => expect(page.getByTestId("content-action-approve")).toHaveAttribute("data-allowed", "false");
async function order(page: Page, topic: string) {
  await open(page, "/content/requests");
  await page.getByTestId("request-topic").fill(topic);
  await page.getByTestId("request-format").selectOption("whatsapp");
  await page.getByTestId("request-language").selectOption("en");
  await page.getByTestId("request-submit").click();
  await expect(page.getByTestId("request-form-done")).toBeVisible();
}
/** The editor takes the order; the free stand-in is made (the button says so). Gives the address of the piece. */
async function accept(page: Page, topic: string): Promise<string> {
  await open(page, "/content/requests");
  const row = page.getByTestId("request-row").filter({ hasText: topic });
  await expect(row.getByTestId("request-accept")).toContainText("simulated, free");
  await row.getByTestId("request-accept").click();
  await sent(page, /\/accept$/, () => page.getByTestId("confirm-submit").click());
  const link = row.getByRole("link", { name: "Open the content" });
  await arrives(page, "/content/requests", () => expect(link).toBeVisible({ timeout: 8_000 }));
  return (await link.getAttribute("href")) as string;
}
async function approve(page: Page, url: string) {
  await arrives(page, url, inState(page, "awaiting_approval"));
  await page.getByTestId("content-action-approve-button").click();
  await page.getByTestId("confirm-submit").click();
  await expect(page.getByTestId("content-action-done")).toContainText("Approved in the rehearsal");
}

test("the Super Admin sets up a client, and its people bring the content to the calendar", async ({ browser }) => {
  test.setTimeout(1_140_000);
  const root = await person(browser, "root");

  await step("Super Admin signs in", async () => {
    await open(root, "/platform/clients");
    await expect(root.getByTestId("onboard-open")).toHaveCount(0); // nobody is signed in, and nothing is shown
    await open(root, "/sign-in");
    await root.getByTestId("sign-in-platform").click();
    await atProvider(root, "root");
    await root.waitForURL((u) => u.pathname === "/");
  });

  await step("client and brands", async () => {
    for (const [id, name, brands] of [[CLIENT, "Harbour Foods", [[ONE, BAKERY], [TWO, CAFE]]], [OTHER, "Quarry Sports", [[`${OTHER}-one`, GYM]]]] as const) {
      await open(root, "/platform/clients");
      await root.getByTestId("onboard-open").click();
      await root.getByTestId("onboard-tenant-id").fill(id);
      await root.getByTestId("onboard-name").fill(name);
      await root.getByTestId("onboard-next").click();
      await root.getByTestId("onboard-next").click(); // no plan
      await expect(root.getByTestId("onboard-add-brand")).toBeVisible();
      for (const [i, [brand, called]] of brands.entries()) {
        await root.getByTestId("onboard-add-brand").click();
        await root.getByTestId("onboard-brand-id").nth(i).fill(brand);
        await root.getByTestId("onboard-brand-name").nth(i).fill(called);
      }
      await root.getByTestId("onboard-next").click();
      await root.getByTestId("onboard-next").click(); // no limits of its own
      await root.getByTestId("onboard-reason").fill("new client");
      await root.getByTestId("onboard-submit").click();
      await expect(root.getByTestId("onboard-done")).toBeVisible();
      await open(root, `/platform/clients/${id}`);
      await root.getByTestId("lifecycle-active").click();
      await reason(root, "lifecycle-dialog", "everything is signed");
      await expect(root.getByTestId("client-detail")).toHaveAttribute("data-status", "active");
      await expect(root.getByTestId("client-paid")).toHaveText("OFF");
      await expect(root.getByTestId("client-publishing")).toHaveText("OFF");
    }
    await shot(root, "01-client");
  });

  await step("the subject area the client may use", async () => {
    await open(root, "/platform/taxonomy");
    await root.getByTestId("taxonomy-seed").click();
    await expect(root.getByTestId("taxonomy-row").first()).toBeVisible();
    await open(root, "/platform/taxonomy/authorizations");
    await root.getByTestId("authz-client").selectOption(CLIENT);
    await optionWith(root.getByTestId("authz-node"), /Baking/);
    await root.getByTestId("authz-open").click();
    await reason(root, "authz-dialog", `bakes bread, ${CLIENT}`);
    // the page lists the subject areas of every client: this one is recognised by its reason
    await expect(root.getByTestId("authz-item").filter({ hasText: "Baking" }).filter({ hasText: `bakes bread, ${CLIENT}` })).toHaveCount(1);
  });

  await step("people are invited and come in with their own account", async () => {
    await open(root, `/platform/clients/${CLIENT}`);
    await root.getByTestId("client-open-workspace").click();
    await root.waitForURL("**/workspace**");
    for (const [who, roles, brand] of [["ada", ["tenant_admin"], ""], ["ben", ["tenant_admin"], ""], ["eve", ["brand_editor", "publisher"], ONE],
      ["cleo", ["sandbox_approver"], ONE], ["cara", ["publisher"], ONE]] as const) {
      await open(root, "/workspace?tab=team");
      await expect(root.getByTestId("ws-invitations")).toBeVisible();
      await root.getByTestId("inv-actor").fill(`${CLIENT}-${who}`);
      await root.getByTestId("inv-name").fill(`${who[0].toUpperCase()}${who.slice(1)} Sample`);
      await root.getByTestId("inv-email").fill(`${who}@example.com`);
      await root.getByTestId("inv-brand").selectOption(brand);
      for (const r of roles) await root.getByTestId(`inv-role-${r}`).check();
      await root.getByTestId("inv-create").click();
      const link = (await root.getByTestId("inv-link").innerText()).trim();
      const p = await person(browser, who);
      await open(p, link);
      await p.getByTestId("invitation-accept").click();
      await atProvider(p, who);
      await p.waitForURL((u) => u.pathname === "/");
    }
  });
  const { ada, ben, eve, cleo } = people;

  await step("the rules of the brand", async () => {
    await open(ada, "/workspace/niches");
    await ada.getByTestId("niches-scope-brand").selectOption(ONE);
    await ada.getByRole("checkbox", { name: /Select .*Baking$/ }).check();
    await ada.getByTestId("niches-save").click();
    await expect(ada.getByTestId("niche-selected-item")).toContainText("selected by");
    await open(ada, "/onboarding");
    await ada.locator(`[data-testid="launch-brand"][data-brand="${ONE}"]`).getByTestId("open-property").click();
    await ada.getByTestId("p-description").fill("Bread and cakes from a small bakery at the harbour.");
    await ada.getByTestId("p-audience").fill("People of the town who bake at home.");
    await ada.getByTestId("step-save").click();
    await expect(ada.getByTestId("panel-places")).toBeVisible();
    await ada.getByTestId("language-en").check();
    await ada.getByTestId("region-IN").check();
    await ada.getByTestId("step-save").click();
    await expect(ada.getByTestId("panel-destinations")).toBeVisible();
    await ada.getByTestId("step-goals").click();
    await ada.getByTestId("goal-metric").fill("approved posts");
    await ada.getByTestId("goal-target").fill("12");
    await ada.getByTestId("goal-unit").fill("posts");
    await ada.getByTestId("goal-owner").selectOption({ label: "Ada Sample" });
    await ada.getByTestId("goal-due").fill("2099-03-31");
    await ada.getByTestId("rights-basis").selectOption("owned");
    await ada.getByTestId("step-save").click();
    await expect(ada.getByTestId("panel-people")).toBeVisible();
    await ada.getByLabel("Cleo Sample").check();
    await ada.getByTestId("step-save").click();
    await expect(ada.getByTestId("panel-accounts")).toBeVisible();
    await ada.getByTestId("step-functions").click();
    for (const f of ["research", "content"]) await ada.getByTestId(`switch-${f}`).check();
    await ada.getByTestId("switch-save").click();
    await ada.getByTestId("step-start").click();
    await expect(ada.getByTestId("dry-ready")).toBeVisible();
    await ada.getByTestId("move-request").click();
    await reason(ada, "move-dialog", "everything is answered");
    await expect(ada.getByTestId("waiting")).toContainText("Asked by Ada Sample");
    await expect(ada.getByTestId("move-activate")).toHaveCount(0); // a second person starts it
    await open(ben, "/onboarding");
    await ben.locator(`[data-testid="launch-brand"][data-brand="${ONE}"]`).getByTestId("open-property").click();
    await ben.getByTestId("step-start").click();
    await ben.getByTestId("move-activate").click();
    await reason(ben, "move-dialog", "looked at every step");
    await expect(ben.getByTestId("property-steps")).toHaveAttribute("data-status", "active");
    await shot(ben, "02-active");
  });

  await step("what the brand says about itself", async () => {
    await open(eve, "/workspace?tab=knowledge");
    for (const [title, content] of [["How the dough rests", "Our rye bread dough rests in the cold room of the bakery."],
      ["Flour for rye bread", "For rye bread at home we use dark rye flour from the mill next door."], ["Keeping rye bread at home", "At home rye bread is stored in a cloth or a wooden box."]]) {
      const form = eve.getByTestId("kb-item");
      await form.getByLabel("Kind").selectOption("knowledge");
      await form.getByTestId("kb-item-title").fill(title);
      await form.getByTestId("kb-item-content").fill(content);
      await form.getByTestId("kb-item-source").fill("the bakery's own notes");
      await form.getByTestId("kb-item-submit").click();
      await expect(eve.getByTestId("kb-item-row").filter({ hasText: title })).toBeVisible();
    }
    await eve.getByTestId("kb-title").fill("How the bakery works");
    await eve.getByTestId("kb-content").fill("The bakery makes rye bread every morning from rye flour, water and salt, and sells it at the harbour.");
    await eve.getByTestId("kb-source").fill("the bakery's own notes");
    await eve.getByTestId("kb-ingest-submit").click();
    await expect(eve.getByTestId("kb-ingest-done")).toContainText("counts at once, because an editor of the brand added it");
  });

  await step("the order, made without the new knowledge", async () => {
    await order(eve, TITLE);
    const href = await accept(eve, TITLE);
    piece = new URL(href, "http://x").pathname;
    await arrives(eve, piece, inState(eve, "awaiting_approval"));
    await expect(eve.getByTestId("content-detail")).toHaveAttribute("data-version", "1");
    expect(await textOf(eve)).not.toContain("nine hours");
    await eve.getByTestId("content-tab-sources").click();
    await expect(eve.getByTestId("content-sources")).toBeVisible();
    await expect(eve.getByTestId("content-sources")).not.toContainText(TITLE);
    await shot(eve, "03-before");
    await open(cleo, piece);
    await cleo.getByTestId("content-action-revision-button").click();
    await sent(cleo, /revision/, () => reason(cleo, "content-revision-dialog", "This is too general. Say what our bakers do."));
    await arrives(cleo, piece, inState(cleo, "revision_required"));
  });

  await step("the Super Admin hands over knowledge, a second person approves it", async () => {
    await open(root, "/platform/feed");
    await root.getByTestId("feed-owner").selectOption(CLIENT);
    await root.getByTestId("feed-way-files").click();
    await root.getByTestId("feed-input").setInputFiles({ name: "cold-rest.txt", mimeType: "text/plain", buffer: Buffer.from(`${FACT}\n`) });
    await root.getByTestId("feed-file-title").fill(TITLE);
    await root.getByTestId("details-brand").selectOption(ONE);
    const mayAi = root.getByTestId("ai-use-answer"); // asked where the installation knows the question
    if (await mayAi.count()) await mayAi.selectOption("allowed");
    await root.getByTestId("feed-send").click();
    const job = root.getByTestId("feed-job").filter({ hasText: TITLE });
    await expect(job.getByTestId("job-stage")).toHaveText(/Ready/, { timeout: 120_000 });
    await shot(root, "04-handed-over");
    await open(ben, "/intelligence/library");
    await ben.getByTestId("library-table").getByRole("row").filter({ hasText: TITLE }).getByTestId("library-table-open").click();
    await ben.getByTestId("entry-approve").click();
    await expect(ben.getByTestId("entry-approved")).toContainText("approved by");
  });

  await step("the same order, made with the new knowledge", async () => {
    await open(eve, piece);
    await eve.getByTestId("content-action-regenerate-button").click();
    await sent(eve, /\/regenerate$/, () => eve.getByTestId("confirm-submit").click());
    await arrives(eve, piece, async () => {
      await expect(eve.getByTestId("content-detail")).toHaveAttribute("data-version", "2", { timeout: 8_000 });
      await inState(eve, "awaiting_approval")();
    });
    expect(await textOf(eve)).toContain("nine hours");
    await eve.getByTestId("content-tab-sources").click();
    await expect(eve.getByTestId("content-sources-table")).toContainText(TITLE); // the reference is recorded with the piece
    await shot(eve, "05-after");
    await eve.getByTestId("content-sources-passport").click();
    await expect(eve.locator('[data-testid="why-ref"][data-usage="cited"]').filter({ hasText: TITLE }).first()).toBeVisible();
  });

  await step("an independent person approves", async () => {
    await open(eve, piece);
    await inState(eve, "awaiting_approval")();
    await mayNotApprove(eve); // who ordered it does not approve it
    await approve(cleo, piece);
    await arrives(eve, piece, inState(eve, "approved"));
  });

  await step("scheduled in the Automation Studio, started by the clock", async () => {
    await open(eve, "/automations");
    await eve.getByTestId("auto-create-open").click();
    await eve.getByTestId("auto-template").filter({ hasText: /WhatsApp educational/i }).first().click();
    await eve.getByTestId("auto-name").fill("Daily baking tip");
    await eve.getByTestId("auto-topic").fill("Storing rye bread at home");
    await eve.getByTestId("auto-create-submit").click();
    await eve.waitForURL(/\/automations\/[0-9a-f-]{36}/);
    const url = eve.url();
    await eve.getByTestId("ver-validate").click();
    await expect(eve.getByTestId("ver-validation")).toHaveAttribute("data-valid", "true");
    await expect(eve.getByTestId("ver-approve")).toBeDisabled(); // whoever wrote it does not approve it, and an editor approves nothing
    await expect(eve.locator("main")).toContainText("Approving an automation version needs this role: Approver or Administrator");
    await open(cleo, url);
    await cleo.getByTestId("ver-approve").click();
    await reason(cleo, "ver-approve-dialog", "fits the brand");
    await expect(cleo.getByTestId("auto-approved")).toContainText("v1");
    await open(eve, url);
    await eve.getByTestId("auto-active").click();
    await eve.getByTestId("confirm-submit").click();
    await expect(eve.getByTestId("auto-detail")).toHaveAttribute("data-status", "active");
    await eve.getByTestId("sched-kind").selectOption("daily");
    await eve.getByTestId("sched-tz").fill("UTC");
    await eve.getByTestId("sched-times").fill(new Date(Date.now() + 130_000).toISOString().slice(11, 16));
    await eve.getByTestId("sched-submit").click();
    await expect(eve.getByTestId("sched-row")).toHaveAttribute("data-status", "active");
    // stopped and set going again by a person, long before its time
    await eve.getByTestId("sched-pause").click();
    await expect(eve.getByTestId("sched-row")).toHaveAttribute("data-status", "paused");
    await expect(eve.getByTestId("sched-cause")).toContainText("Paused by a person");
    await eve.getByTestId("sched-resume").click();
    await expect(eve.getByTestId("sched-row")).toHaveAttribute("data-status", "active");
    await shot(eve, "06-scheduled");
    // nobody presses anything: the run is there because its time came
    await arrives(eve, url, () => expect(eve.getByTestId("run-row").first()).toHaveAttribute("data-status", "awaiting_approval", { timeout: 6_000 }), 420);
    await shot(eve, "07-run");
    await eve.getByTestId("run-link").first().click();
    const href = (await eve.getByTestId("run-piece").getByRole("link").getAttribute("href")) as string;
    await approve(cleo, href);
    dailyPiece = href;
    // approved, and there it stays: "Publishing" of the property is off, so not even a date is prepared, and the page says so
    await arrives(eve, url, () => expect(eve.getByTestId("run-failure").first()).toHaveAttribute("data-code", "SCHEDULING_HELD", { timeout: 6_000 }));
    await expect(eve.getByTestId("run-failure").first()).toContainText("The content is approved, but its schedule could not be prepared");
    await eve.getByTestId("run-link").first().click();
    await expect(eve.getByTestId("run-piece")).toBeVisible();
    await open(eve, url);
    await eve.getByTestId("auto-archived").click();
    await eve.getByTestId("confirm-submit").click();
    await expect(eve.getByTestId("auto-detail")).toHaveAttribute("data-status", "archived");
  });

  // ---- the date: with a practice connection only. No real channel exists here, and none is ever called. -----------------------
  const daily = "Storing rye bread at home";
  const openProperty = async (p: Page, at: string) => {
    await open(p, "/onboarding");
    await p.locator(`[data-testid="launch-brand"][data-brand="${ONE}"]`).getByTestId("open-property").click();
    await p.getByTestId(`step-${at}`).click();
  };
  const askForPublishing = async (on: boolean) => {
    await openProperty(ada, "functions");
    await ada.getByTestId("switch-publishing").setChecked(on);
    await ada.getByTestId("switch-save").click();
    await reason(ada, "switch-dialog", on ? "the practice channel is there" : "nothing more goes out");
  };
  const inCalendar = async (): Promise<Locator> => {
    await open(eve, "/calendar?view=list");
    await eve.getByTestId("calendar-entry").filter({ hasText: daily }).first().click();
    const entry = eve.getByTestId("calendar-detail");
    await expect(entry).toContainText(daily);
    return entry;
  };
  const noDate = async () => {
    const entry = await inCalendar();
    await expect(entry).toHaveAttribute("data-status", "APPROVED");
    await expect(entry).toContainText(/20\d\d-\d\d-\d\d \d\d:\d\d/); // the planned day
    await entry.getByTestId("schedule-button").click();
    await expect(entry).toContainText(/switched off/i);
    await expect(entry).toHaveAttribute("data-status", "APPROVED");
    await expect(entry.getByTestId("prepared-schedule")).toHaveCount(0);
  };

  await step("without a channel Publishing cannot be switched on, and the piece gets no date", async () => {
    await noDate();
    await shot(eve, "07a-no-date");
    await askForPublishing(true);
    await expect(ada.getByTestId("property-error")).toContainText("Publishing needs a connected account whose permission a second person confirmed");
    await ada.getByTestId("step-accounts").click();
    await expect(ada.getByTestId("typed-functions")).toContainText("not saved"); // the page keeps what was chosen, and says it is not saved
    await openProperty(ben, "functions");
    await expect(ben.getByTestId("switch-publishing")).not.toBeChecked();
    await expect(ben.getByTestId("switch-waiting")).toHaveCount(0); // nothing was even asked
    await shot(ada, "07b-refused");
  });

  await step("a practice channel, confirmed by a second person, and Publishing switched on by two", async () => {
    await open(eve, "/workspace?tab=accounts");
    await eve.getByTestId("acc-platform").selectOption("whatsapp");
    await eve.getByTestId("acc-handle").fill("harbour-bakery-practice");
    await eve.getByTestId("acc-name").fill("Harbour Bakery practice channel");
    await eve.getByTestId("acc-cred").fill("vault://clients/harbour/whatsapp/practice"); // a place, no key; nothing is kept there
    await eve.getByTestId("acc-submit").click();
    for (const to of ["pending_authorization", "connected_synthetic"]) {
      await eve.getByTestId("acc-transition").selectOption(to);
      if (to === "connected_synthetic") await expect(eve.getByTestId("acc-transition-dialog")).toContainText("no real platform authorization is made and live publishing stays OFF");
      await reason(eve, "acc-transition-dialog", "practice only");
      await expect(eve.getByTestId("acc-transition-dialog")).toHaveCount(0);
    }
    await expect(eve.getByTestId("ws-accounts")).toContainText("Connected for testing");
    await expect(eve.getByTestId("ws-accounts")).toContainText(/posting for real OFF/i);
    // without its property the gate refuses everything from this account: the page says it and leads to the choice
    const row = eve.getByTestId("acc-row");
    await expect(row.getByTestId("acc-no-property")).toContainText("Nothing can be published from this account until it belongs to a place.");
    const account = (await row.getAttribute("data-account")) as string;
    await row.getByTestId("acc-choose-property").click();
    await eve.getByTestId("acc-edit-prop").selectOption((await ada.getByTestId("property-steps").getAttribute("data-property")) as string);
    await eve.getByTestId("acc-edit-save").click();
    await expect(row.getByTestId("acc-property")).toBeVisible();
    await openProperty(ada, "accounts");
    await ada.getByTestId("route-account").selectOption(account);
    await ada.getByTestId("route-what").selectOption("publish|channel_update");
    await ada.getByTestId("route-add").click();
    await ada.getByTestId("proof-name").click();
    await ada.getByTestId("proof-ref").fill("practice only: no contract, no real channel");
    await ada.getByTestId("proof-save").click();
    await expect(ada.getByTestId("route-row")).toHaveAttribute("data-proof", "declared");
    await expect(ada.getByTestId("proof-confirm")).toBeDisabled(); // not by the person who named it
    await openProperty(ben, "accounts");
    await ben.getByTestId("proof-confirm").click();
    await expect(ben.getByTestId("route-row")).toHaveAttribute("data-proof", "verified");
    await ben.getByTestId("route-mode").selectOption("manual"); // a person starts it; never by itself
    await expect(ben.getByTestId("route-row")).toHaveAttribute("data-mode", "manual");
    await askForPublishing(true);
    await expect(ada.getByTestId("switch-waiting")).toContainText("Publishing");
    await openProperty(ben, "functions");
    await expect(ben.getByTestId("switch-publishing")).not.toBeChecked(); // asked is not on
    await ben.getByTestId("switch-confirm").click();
    await reason(ben, "switch-decision", "looked at the practice channel");
    await expect(ben.getByTestId("switch-publishing")).toBeChecked();
    await shot(ben, "07c-on");
  });

  await step("the approved piece gets its date, and the calendar shows it", async () => {
    let entry = await inCalendar();
    await entry.getByTestId("schedule-button").click();
    await expect(entry.getByTestId("prepared-schedule")).toContainText("Nothing is published and nothing goes out by itself", { timeout: 90_000 });
    entry = await inCalendar();
    await expect(entry).toHaveAttribute("data-status", "SCHEDULE_PREPARED");
    await expect(entry.getByTestId("prepared-schedule")).toContainText(/Time prepared: .*20\d\d/);
    await shot(eve, "07d-date");
  });

  /** A publication of exactly the approved piece on the practice channel. On purpose no page offers this: this piece has sample words and
   *  an approval for the rehearsal only, and the pages plan a post only from an approval for publication. */
  const publication = async (href: string, at: Date | null): Promise<string> => {
    const id = href.split("?")[0].split("/").pop() as string;
    const { approval } = (await call(eve, "GET", `content/items/${id}`)).body;
    const accounts = await call(eve, "GET", `accounts?brand_id=${ONE}`);
    await open(eve, href);
    const made = await call(eve, "POST", "publishing/jobs", { account_id: accounts.body.items[0].account_id, asset_sha256: approval.asset_hash, approval_id: approval.approval_id,
      format: "channel_update", content: { text: await textOf(eve), media_type: "none" }, ...(at ? { not_before: at.toISOString() } : {}) });
    expect(made.status, JSON.stringify(made.body)).toBe(201);
    return made.body.job_id;
  };
  const inHistory = async (job: string): Promise<Locator> => {
    await open(eve, "/workspace?tab=publishing");
    await eve.locator(`[data-testid="pub-row"][data-job="${job}"]`).getByTestId("pub-open").click();
    const detail = eve.getByTestId("pub-detail");
    await expect(detail).toContainText("test data");
    await expect(detail).toContainText("live OFF");
    return detail;
  };
  const nothingWentOut = async (detail: Locator, state: string, code: string) => {
    await expect(detail.getByTestId("pub-last-code")).toHaveAttribute("data-code", code);
    await expect(eve.locator('[data-testid="pub-row"][data-state="PUBLISHED"]')).toHaveCount(0);
    await expect(detail.getByTestId("pub-state")).toHaveAttribute("data-state", state);
    await expect(detail.getByTestId("pub-receipt")).toHaveText("not reported"); // no receipt at all, so none that looks real
  };

  await step("at its time nothing goes out, and the page says why", async () => {
    const at = new Date(Date.now() + 45_000);
    const job = await publication(dailyPiece, at);
    const start = await call(eve, "POST", `publishing/jobs/${job}/start`, {}); // the part that would send by itself does not run
    expect([start.status, start.body.error_code]).toEqual([409, "PUBLISHER_WORKER_DISABLED"]);
    await open(eve, "/calendar?view=list");
    await expect(eve.getByTestId("calendar-publication")).toHaveCount(1);
    await eve.waitForTimeout(Math.max(0, at.getTime() - Date.now()) + 5_000);
    let detail = await inHistory(job);
    await expect(detail.getByTestId("pub-state")).toHaveAttribute("data-state", "PENDING"); // its time has passed
    await detail.getByTestId("pub-execute").click();
    await expect(eve.getByTestId("pub-action-done")).toBeVisible();
    detail = await inHistory(job);
    await nothingWentOut(detail, "RECONCILE_REQUIRED", "MANUAL_WORK_ORDER_ISSUED"); // a note for a person who posts by hand, and no more
    await shot(eve, "07e-at-its-time");
  });

  await step("switched off again: no date and no publication, and both say so", async () => {
    await askForPublishing(false);
    await expect(ada.getByTestId("switch-publishing")).not.toBeChecked(); // off counts at once, one person is enough
    const job = await publication(piece, null);
    let detail = await inHistory(job);
    await detail.getByTestId("pub-execute").click();
    await expect(eve.getByTestId("pub-action-done")).toBeVisible();
    detail = await inHistory(job);
    await nothingWentOut(detail, "DENIED", "PROPERTY_SWITCH_OFF");
    await shot(eve, "07f-off");
    const entry = await inCalendar();
    await expect(entry).toHaveAttribute("data-status", "SCHEDULE_PREPARED"); // a date that was prepared before stays until a person takes it back
    await entry.getByTestId("cancel-schedule-button").click();
    await expect(entry).toHaveAttribute("data-status", "APPROVED");
    await noDate();
  });

  await step("the Super Admin sees the result and who decided", async () => {
    await open(root, `${piece}?tenant=${CLIENT}`);
    await inState(root, "approved")();
    expect(await textOf(root)).toContain("nine hours");
    await mayNotApprove(root); // reads, never decides for a client
    await shot(root, "08-result");
    await open(root, "/activity");
    await root.getByTestId("scope-client").selectOption(CLIENT);
    await optionWith(root.getByTestId("activity-person"), /Cleo Sample/); // the list is long by now: a person looks for one person
    const entry = root.getByTestId("activity").getByRole("row").filter({ hasText: "Decided on a piece" }).filter({ hasText: "Cleo Sample" });
    await expect(entry.first()).toBeVisible();
    await expect(root.locator(`a[href*="${piece}"]`).filter({ hasText: "Decided on a piece" }).first()).toBeVisible();
    await shot(root, "09-history");
    expect(problems).toEqual([]);
  });
});

test("the client signs in, orders, sees the result and says what they think", async ({ browser }) => {
  test.setTimeout(420_000);
  const { eve, cleo } = people;
  await people.cara.context().close(); // a new day: nothing of the first visit is left
  const cara = await person(browser, "cara");
  const topic = "Flour for rye bread at home";

  await step("the client signs in", async () => {
    await open(cara, "/sign-in");
    await cara.getByTestId("sign-in-client").fill(CLIENT);
    await cara.getByTestId("sign-in-go").click();
    await atProvider(cara, "cara");
    await expect(cara.getByTestId("choose-brand")).toContainText(BAKERY);
    await expect(cara.getByTestId("choose-brand")).not.toContainText(CAFE);
    await cara.getByTestId("choose-brand").getByRole("button", { name: BAKERY }).click();
    await atProvider(cara, "cara");
    await cara.waitForURL((u) => u.pathname === "/");
    await expect(cara.locator("body")).toContainText(BAKERY);
  });

  await step("only the own brand, nothing of the operator", async () => {
    const ask = async (path: string) => {
      const r = await cara.request.get(`/api/sandbox/${path}`);
      return { status: r.status(), text: await r.text() };
    };
    for (const path of ["platform/clients", `clients/${OTHER}`, `knowledge?brand_id=${TWO}`, `content/items?tenant_id=${OTHER}`]) {
      const got = await ask(path);
      expect([403, 404], path).toContain(got.status);
      expect(got.text, path).not.toMatch(new RegExp(`${CAFE}|${GYM}|Quarry Sports`));
    }
    expect((await ask("brands")).text).not.toMatch(new RegExp(`${TWO}|${CAFE}`));
    for (const path of ["/", "/content", "/plan", "/activity"]) {
      await open(cara, path);
      await expect(cara.locator("main")).toBeVisible();
      await expect(cara.locator("body"), path).not.toContainText(new RegExp(`${CAFE}|${GYM}|Quarry Sports`));
      await expect(cara.locator('nav a[href="/platform"], nav a[href^="/platform/"]'), path).toHaveCount(0);
    }
    await open(cara, "/platform/clients");
    await expect(cara.getByTestId("clients-table")).toHaveCount(0);
    await expect(cara.getByTestId("onboard-open")).toHaveCount(0);
    await shot(cara, "10-refused");
  });

  await step("the client orders and sees the result", async () => {
    await order(cara, topic);
    const href = await accept(eve, topic);
    await approve(cleo, href);
    await arrives(cara, href, inState(cara, "approved"));
    expect((await textOf(cara)).length).toBeGreaterThan(40);
    await shot(cara, "11-result");
  });

  await step("the client says what they think", async () => {
    await cara.getByTestId("content-tab-feedback").click();
    await cara.getByTestId("feedback-verdict").selectOption("use");
    await cara.getByTestId("feedback-wish").fill("Name the kind of flour in the first line.");
    await cara.getByTestId("feedback-save").click();
    await expect(cara.getByTestId("feedback-action-done")).toContainText("Stored");
    await expect(cara.getByTestId("feedback-entry").first()).toContainText("Name the kind of flour");
    await shot(cara, "12-feedback");
    expect(problems).toEqual([]);
  });
});
