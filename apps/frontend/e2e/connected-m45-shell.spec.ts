/**
 * Mission 45: the shell and the start pages against the hermetic fixture backend: whose menu it is, the bar at the
 * bottom of a phone, search, where a page stands, the one element for the state of the system, the overview of the owner
 * and of the team, the activity history, and a choice of client and days that stays from page to page.
 */
import { expect, test, type Page } from "@playwright/test";
import { T, err, installM37, type Call } from "./fixtures/m37-backend";
import { CID, CID2, RUN, activity, command, list, m41Gets, portalMe, serveMedia, statusCounts, summary, universe } from "./fixtures/m41-backend";

const asked = (calls: Call[], path: string) => calls.filter((c) => c.path === path).map((c) => Object.fromEntries(new URLSearchParams(c.search)));
const operator = { ...portalMe("admin"), actor_id: "fx-operator", platform_role: "platform_operator", roles: ["operator"], permissions: [] };
const wide = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

test.describe("the overview of the owner", () => {
  test("figures with their change, what is not measured says why, and every figure opens its records", async ({ page }) => {
    await installM37(page, m41Gets("admin"));
    await page.goto("/");
    await expect(page.getByTestId("command-home")).toHaveAttribute("data-view", "owner");
    await expect(page.getByTestId("figure-made")).toContainText("+50 % on the period before");
    await expect(page.getByTestId("figure-made")).toContainText("1 is a test piece");
    await expect(page.getByTestId("figure-health")).toContainText("80 %");
    await expect(page.getByTestId("figure-reach")).toHaveAttribute("data-measured", "false");
    await expect(page.getByTestId("figure-reach")).toContainText("No channel is connected");
    await expect(page.getByTestId("figure-reach")).not.toContainText("0");
    await expect(page.getByTestId("figure-health")).toHaveAttribute("href", "/content?status=failed&status=held");
    const queue = page.getByTestId("decision-item");
    await expect(queue).toHaveCount(2);
    await expect(queue.first()).toHaveAttribute("data-level", "high");
    await expect(queue.nth(1)).toContainText("Test piece");
    await expect(queue.nth(1).getByRole("link", { name: "Look at it" })).toHaveAttribute("href", `/content/${CID}?tenant=fx-client-a`);
    await expect(queue.nth(1)).toContainText("Waits for an approver"); // the platform reads, the client's team decides
    await expect(page.getByTestId("pulse-strip")).toContainText("1 wait for an approver");
    await expect(page.getByTestId("who-decides")).toContainText("Approver or Financial reviewer");
    await expect(page.locator('[data-brand="fx-brand-c"]')).toContainText("not measured");
    await expect(page.locator('[data-brand="fx-brand-c"]')).toContainText("In the hands of fx-operator");
  });

  test("the chart can be read with the keyboard and as a table", async ({ page }) => {
    await installM37(page, m41Gets("admin"));
    await page.goto("/");
    const chart = page.getByTestId("made-trend").getByRole("img");
    await chart.focus();
    await page.keyboard.press("ArrowRight");
    await expect(chart).toHaveAttribute("aria-label", /15 Dec: 1 pieces/);
    await page.getByTestId("trend-table").click();
    await expect(page.getByTestId("made-trend").getByRole("row")).toHaveCount(8);
  });

  test("a channel of the map opens its pieces; one without an account says so", async ({ page }) => {
    await installM37(page, m41Gets("admin"));
    await page.goto("/");
    await expect(page.getByTestId("universe-x")).toContainText("no account");
    await expect(page.getByTestId("universe-youtube")).toContainText("1 running");
    await page.getByTestId("universe-instagram").click();
    await expect(page).toHaveURL(/\/content\?platform=instagram$/);
    await expect(page.getByTestId("content-filter-platform")).toHaveValue("instagram");
  });

  test("days, client and brand are asked of the server and stay on the next page and after a reload", async ({ page }) => {
    const log = await installM37(page, m41Gets("admin"));
    await page.goto("/");
    await page.getByTestId("scope-days-30").click();
    await expect.poll(() => asked(log.calls, "command-overview").at(-1)).toEqual({ days: "30" });
    await page.getByRole("button", { name: "Fixture Brand A" }).click();
    await expect.poll(() => asked(log.calls, "command-overview").at(-1)).toEqual({ days: "30", tenant_id: "fx-client-a", brand_id: "fx-brand-a" });
    await page.reload();
    await expect(page.getByTestId("scope-days-30")).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("scope-client")).toHaveValue("fx-client-a");
    await page.goto("/content");
    await expect(page.getByTestId("content-filter-client")).toHaveValue("fx-client-a");
    await expect.poll(() => asked(log.calls, "content/items").at(-1)?.brand_id).toBe("fx-brand-a");
  });

  test("an empty platform shows no figure that nobody measured", async ({ page }) => {
    const none = command(true, { brands: [], brands_total: 0, decisions: [], decisions_total: 0, health: { before: null, ended: 0, good: 0, value: null }, made: { before: 0, series: [0, 0, 0, 0, 0, 0, 0], series_before: [0, 0, 0, 0, 0, 0, 0], test_fixture: 0, value: 0 } });
    await installM37(page, m41Gets("admin", { "command-overview": none }));
    await page.goto("/");
    await expect(page.getByTestId("figure-made")).toContainText("as in the period before");
    await expect(page.getByTestId("figure-health")).toHaveAttribute("data-measured", "false");
    await expect(page.getByTestId("decision-queue")).toContainText("No piece waits for a decision");
    await expect(page.getByTestId("brand-health")).toContainText("No brand yet");
  });
});

test.describe("the universe", () => {
  const levels = (admin: boolean) => (c: Call) => (c.path === "universe" ? { status: 200, body: universe(admin, c.search) } : undefined);

  test("from every client down to one piece and up again; the address names the place", async ({ page }) => {
    await installM37(page, m41Gets("admin"), levels(true));
    await serveMedia(page);
    await page.goto("/universe");
    await page.getByTestId("universe-fx-client-a").click();
    await expect(page).toHaveURL(/\/universe\?client=fx-client-a$/);
    await page.getByTestId("universe-fx-brand-a").click();
    await expect(page.getByTestId("universe-telegram")).toContainText("no account");
    await page.getByTestId("universe-instagram").click();
    await expect(page).toHaveURL(/client=fx-client-a&brand=fx-brand-a&channel=instagram$/);
    await expect(page.getByTestId("universe-path")).toContainText("All clients");
    await expect(page.getByTestId("universe-path").locator("[aria-current]")).toHaveText("Instagram");
    await page.reload();
    await expect(page.getByTestId("universe-parts-row")).toContainText("Test piece");
    await page.getByTestId("universe-out").click();
    await expect(page.getByTestId("universe-youtube")).toContainText("1 running");
    await page.goBack();
    await page.getByTestId(`universe-${CID}`).click();
    await expect(page).toHaveURL(new RegExp(`/content/${CID}\\?tenant=fx-client-a$`));
  });

  test("an address with a brand and no client opens every client", async ({ page }) => {
    const log = await installM37(page, m41Gets("admin"), levels(true));
    await page.goto("/universe?brand=fx-brand-a");
    await expect(page.getByTestId("universe-fx-client-a")).toBeVisible();
    expect(log.calls.filter((c) => c.path === "universe" && c.search.includes("brand_id"))).toEqual([]);
    await page.goto("/universe?tenant=fx-client-a&brand=fx-brand-a");
    await expect(page.getByTestId("universe-path")).toContainText("Fixture Brand A");
  });

  test("two hundred clients: the list starts short, the search looks through all of them", async ({ page }) => {
    const first = universe(true, "");
    const parts = Array.from({ length: 200 }, (_, i) => ({ ...(first.parts as Record<string, unknown>[])[1], id: `fx-many-${i}`, tenant_id: `fx-many-${i}`, name: `Many clients ${i}` }));
    await installM37(page, m41Gets("admin"), (c) => (c.path === "universe" && !c.search.includes("tenant_id") ? { status: 200, body: { ...first, parts, total: 200 } } : levels(true)(c)));
    await page.goto("/universe");
    const rows = page.getByTestId("universe-parts-row");
    await expect(rows).toHaveCount(50);
    await expect(page.getByTestId("universe-find")).toContainText("50 of 200");
    await page.getByTestId("universe-find-search").fill("clients 187");
    await expect(rows).toHaveCount(1);
    await expect(rows.getByRole("link")).toHaveText("Many clients 187");
    await page.getByTestId("universe-find-search").fill("nobody");
    await expect(page.getByTestId("universe-page")).toContainText("No client has this name.");
    await page.getByTestId("universe-find-search").fill("");
    await page.getByTestId("universe-all").click();
    await expect(rows).toHaveCount(200);
  });

  test("a client starts at the own brands and names no client", async ({ page }) => {
    const log = await installM37(page, m41Gets("editor"), levels(false));
    await page.goto("/universe");
    await expect(page.getByTestId("universe-path")).not.toContainText("All clients");
    await page.getByTestId("universe-parts").getByRole("link", { name: "Fixture Brand A" }).click();
    await expect(page).toHaveURL(/\/universe\?brand=fx-brand-a$/);
    await expect.poll(() => asked(log.calls, "universe").at(-1)).toEqual({ days: "7", brand_id: "fx-brand-a" });
    expect(asked(log.calls, "universe").every((q) => !("tenant_id" in q))).toBe(true);
  });
});

const watchdog = (o: Record<string, unknown> = {}) => ({ status: "OK", reason: "fixture", checked_at: T, last_activity_at: T, age_s: 2, stale_after_s: 60, services: [], open_incidents: [], active_freezes: [], synthetic: true, ...o });
const incident = { incident_id: "fx-incident", service_id: "fx-worker", scope: "global", kind: "STALE_HEARTBEAT", severity: "SEV2", status: "OPEN", escalation_level: 1, acknowledged: false, service_recovered: false, opened_at: T };

const THREE = ["one", "two", "three"].map((k) => ({ ...incident, incident_id: `fx-${k}` }));
/** A person with a session, as the sign-in service answers it. */
const signedIn = (c: { path: string; method: string }) =>
  c.path === "/api/auth/session" ? { body: { session_id: "fx-session", actor_id: "fx-admin", roles: ["platform_admin"], scope: { tenant_id: "platform-operator", brand_id: null, property_id: null }, human: true, auth_method: "oidc", idle_expires_in_s: 600, absolute_expires_in_s: 6000 } } : undefined;

test("AI services: the light is green only when one is set up", async ({ page }) => {
  const service = (id: string, configured: boolean) => ({ provider_id: id, name: id, kind: "real", configured, circuit_state: "CLOSED" });
  const tile = page.getByTestId("pulse-services");
  for (const [set, tone, text] of [[0, "warn", "0 of 3"], [1, "ok", "1 of 3"]] as const) {
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await installM37(page, m41Gets("admin", { providers: { items: ["fx-one", "fx-two", "fx-three"].map((id, i) => service(id, i < set)), synthetic: true } }));
    await page.goto("/");
    await expect(tile).toContainText(text);
    await expect(tile).toHaveAttribute("data-tone", tone);
  }
});

test("the state of the system is the worst that is known, never green by hope", async ({ page }) => {
  const seen = page.getByTestId("health-indicator");
  const with_ = async (over: Record<string, unknown>) => {
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await installM37(page, m41Gets("admin", over));
    await page.goto("/");
  };
  await with_({ "watchdog/state": watchdog() });
  await expect(seen).toContainText("All services work");
  await with_({ "watchdog/state": watchdog({ open_incidents: [incident] }) });
  await expect(seen).toContainText("1 incident open");
  await expect(page.getByTestId("pulse-incidents")).toContainText("1 open");
  // every service works again: a record to close, and no page calls it a stop, because it stops nothing
  await with_({ "watchdog/state": watchdog({ open_incidents: [{ ...incident, service_recovered: true }], active_freezes: [{ scope: "global", incident_id: "fx-incident", actions: ["publish"], frozen_at: T }] }) });
  await expect(seen).toContainText("1 incident to close");
  await expect(page.getByTestId("pulse-incidents")).toContainText("1 to close");
  await expect(page.getByTestId("pulse-stops")).toContainText("None");
  await seen.click();
  const meaning = (await page.getByTestId("state-meaning").innerText()).trim();
  expect(meaning).toContain("switches nothing off");
  await page.goto("/health");
  await expect(page.getByTestId("watchdog-freezes")).toHaveText(meaning);
  await with_({ "watchdog/state": watchdog({ status: "STALE" }), "work/stops": { active: [], recent: [], on_the_server: [{ level: "global", key: "*" }], may_stop: true } });
  await expect(seen).toContainText("Services answer, not watched");
  await expect(page.getByTestId("pulse-incidents")).toContainText("Not known");
  await expect(page.getByTestId("pulse-stops")).toContainText("1");
});

test("behind the work: how long somebody waits, services and backup; what nobody measured says so", async ({ page }) => {
  await installM37(page, m41Gets("admin"));
  await page.goto("/");
  await expect(page.getByTestId("pulse-oldest")).toContainText("ago");
  await expect(page.getByTestId("pulse-backup")).toContainText("Not measured");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, m41Gets("admin", { "guardian/overview": { measurements: [{ measure: "backup_age", value: 5.2, state: "ok", old: false, detail: { text: "The newest backup is complete." } }] } }));
  await page.goto("/");
  await expect(page.getByTestId("pulse-backup")).toContainText("5 h ago");
});

test("the side panel names the build the server runs; without one it says so", async ({ page }) => {
  const gets = m41Gets("admin");
  await installM37(page, { ...gets, context: { ...(gets.context as Record<string, unknown>), build: { source: "checkout", commit: "ab12cd34", built_at: T, changed: false } } });
  await page.goto("/");
  await expect(page.getByTestId("build")).toContainText("ab12cd34");
  await expect(page.locator("body")).not.toContainText("0.0.0");
  expect((await page.getByTestId("build").innerText()).split("\n")).toHaveLength(2); // the commit and its day never run into each other
  // a long menu scrolls by itself: the box stays whole, and the open page is in sight
  for (const [w, h] of [[1366, 768], [1440, 900], [1280, 620]] as const) {
    await page.setViewportSize({ width: w, height: h });
    for (const path of ["/calendar", "/client-studio"]) {
      await page.goto(path);
      await expect(page.locator('#app-menu [aria-current="page"]')).toBeInViewport({ ratio: 1 });
      await expect(page.getByTestId("sidebar-meta")).toBeInViewport({ ratio: 1 });
    }
  }
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, gets);
  await page.goto("/");
  await expect(page.getByTestId("build")).toHaveText("not reported");
});

test("an answer the page cannot read, a failure of the service and a lost connection are told apart", async ({ page }) => {
  const at = page.getByTestId("connection-error");
  await installM37(page, m41Gets("admin", { "guardian/backups": { backup_at: "2026-12-27T00:00:00+00:00" } }));
  await page.goto("/platform/guardian/backups");
  await expect(at).toHaveAttribute("data-state", "UNREADABLE");
  await expect(at).toContainText("nothing of it is shown");
  await expect(at.getByText("snake_case")).toBeHidden(); // for the person who looks into it, folded
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, m41Gets("admin"), (c) => (c.path === "guardian/backups" ? err(500, "INTERNAL", "It broke.") : undefined));
  await page.goto("/platform/guardian/backups");
  await expect(at).toHaveAttribute("data-state", "FAILED");
  await expect(at).not.toContainText("cannot be reached");
  await page.route("**/api/sandbox/guardian/backups*", (r) => r.abort());
  await page.goto("/platform/guardian/backups");
  await expect(at).toHaveAttribute("data-state", "NO_CONNECTION");
});

test("a client's own plan and data are explained to the platform team, not asked for; no search leads there", async ({ page }) => {
  const log = await installM37(page, m41Gets("admin"));
  for (const path of ["/plan", "/my-data"]) {
    await page.goto(path);
    await expect(page.getByTestId("portal-guard")).toContainText("Open the client under Clients");
    await expect(page.getByTestId("portal-guard").getByRole("link", { name: "Clients", exact: true })).toHaveAttribute("href", "/platform/clients");
    await expect(page.locator(`#app-menu a[href="${path}"]`)).toHaveCount(0);
  }
  expect(log.calls.filter((c) => /my-(plan|data)/.test(c.path))).toEqual([]);
  for (const words of ["Plan & Credits", "Your Data"]) {
    await page.keyboard.press("Control+k");
    await page.getByTestId("find-input").fill(words);
    await expect(page.getByTestId("find").getByRole("status")).not.toHaveText("Searching…");
    await expect(page.getByTestId("find-hit").filter({ hasText: words })).toHaveCount(0);
    await page.keyboard.press("Escape");
  }
});

test("on a phone what waits stands before the charts and the map is folded", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await installM37(page, m41Gets("admin"));
  await page.goto("/");
  const top = async (id: string) => (await page.getByTestId(id).boundingBox())!.y;
  await expect(page.getByTestId("decision-queue")).toBeVisible();
  expect(await top("decision-queue")).toBeLessThan(await top("made-trend"));
  await expect(page.getByTestId("universe")).toHaveJSProperty("open", false);
  await page.getByTestId("universe").locator("summary").click();
  await expect(page.getByTestId("universe-youtube")).toBeVisible();
});

test("the start page offers a decision only to a person who may take it, and says who can", async ({ page }) => {
  const strip = page.getByTestId("pulse-strip"), row = page.getByTestId("activity-review").getByTestId("content-row").first(), who = page.getByTestId("who-decides");
  await installM37(page, m41Gets("editor")); // an administrator of the client without the role Approver
  await serveMedia(page);
  await page.goto("/");
  await expect(strip).toContainText("1 wait for an approver");
  await expect(row.getByTestId("content-quick")).toHaveText(/^Look at it/);
  await expect(who).toContainText("A person with the role Approver or Financial reviewer can. 2 people in your team have it.");
  await expect(page.getByTestId("client-home")).not.toContainText(/Review and decide|for you to decide|to decide|@/);

  await page.unrouteAll({ behavior: "ignoreErrors" });
  const gets = m41Gets("approver");
  await installM37(page, gets);
  await serveMedia(page);
  await page.goto("/");
  await expect(strip).toContainText("1 to decide");
  await expect(row.getByTestId("content-quick")).toHaveText(/^Review and decide/);
  await expect(who).toHaveCount(0);

  // the same approver made this piece: the server refuses it, so the page does not offer it
  const items = gets["content/items"] as { items: Record<string, unknown>[] };
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, { ...gets, "content/items": { ...items, items: [{ ...items.items[0], may_decide: false }] } });
  await serveMedia(page);
  await page.goto("/");
  await expect(row.getByTestId("content-quick")).toHaveText(/^Look at it/);
  await expect(who).toContainText("nobody approves a piece of their own");
});

test("the page of approvals offers a decision only where the server would take it, and says why not", async ({ page }) => {
  const who = page.getByTestId("approver-status"), row = page.getByTestId("approval-row").first(), approve = row.getByTestId("approve-button");
  const base = m41Gets("editor"), list = base.approvals as { items: Record<string, unknown>[] };
  const answer = (may: boolean, why: string | null, publish = why) => ({ ...base, approvals: { ...list, next_cursor: null, deciding: { may_decide: may, people: 2, roles: ["sandbox_approver", "financial_reviewer"] }, items: [{ ...list.items[0], group: "content", why_not: why, why_not_publish: publish }] } });
  const show = async (may: boolean, why: string | null, publish = why) => {
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await installM37(page, answer(may, why, publish));
    await page.goto("/approvals");
  };
  await show(false, "ROLE"); // the role names of the account play no part: all three have the same ones here
  await expect(who).toContainText("No. A person with the role Approver or Financial reviewer can. 2 people in your team have it.");
  await expect(approve).toBeDisabled();
  await expect(row).toContainText("Your account cannot decide about this");
  await show(true, null);
  await expect(who).toContainText("Yes. Nobody can approve a piece they made or asked for.");
  await expect(approve).toBeEnabled();
  await expect(row.getByTestId("reject-button")).toBeEnabled();
  await show(true, "OWN_WORK");
  await expect(who).toContainText("Yes.");
  await expect(approve).toBeDisabled();
  await expect(row).toContainText("another approver decides about it");
  await show(true, null, "NO_ACCOUNT"); // a rehearsal and a refusal stay open to them
  await expect(row.getByTestId("approval-no-publish")).toContainText("signed in with an account of their own. Here you can approve it in the rehearsal or reject it.");
  await expect(approve).toBeEnabled();
  await expect(row.getByTestId("reject-button")).toBeEnabled();
});

test("the approvals of a platform administrator name the client of the address and lead to its pieces", async ({ page }) => {
  const base = m41Gets("admin"), empty = { ...(base.approvals as object), items: [], next_cursor: null, counts: { pending: 0, approved: 0, rejected: 0, revoked: 0, working_steps: 0, drafts: 0 }, deciding: { may_decide: false, people: 0, roles: ["sandbox_approver"] } };
  const one = { ...(base.approvals as { items: Record<string, unknown>[] }).items[0], approval_id: "fx-approval-c9", display_title: "Bread for beginners", group: "content", decision: "PENDING", why_not: "ROLE" };
  const queue = { ...empty, items: [one], counts: { ...empty.counts, pending: 2, drafts: 1, stopped: 1 } };
  const log = await installM37(page, { ...base, approvals: empty }, (c) => (c.path === "approvals" && c.search.includes("tenant_id=fx-client-a") ? { body: queue } : undefined));
  const row = page.getByTestId("client-waiting"), main = page.locator("main");
  await page.goto("/approvals?tenant=fx-client-a");
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("Fixture Client A · 1 piece waits for a decision");
  await expect(row.getByRole("link")).toHaveAttribute("href", "/content?client=fx-client-a&status=awaiting_approval");
  await expect(page.getByTestId("approver-status")).toContainText("The approvers of each client decide about its content. You can read all of it, and every look is recorded.");
  const list = page.getByTestId("client-queue"), read = list.getByTestId("client-queue-row");
  await expect(read).toHaveCount(1); // the approvals themselves, to read
  await expect(read).toContainText("Bread for beginners");
  await expect(list.getByTestId("client-queue-PENDING")).toContainText("2");
  await expect(list.getByTestId("client-queue-drafts")).toHaveText("1 of the pending ones is a draft: a text that is not in the content list.");
  await expect(list.getByTestId("approvals-stopped")).toContainText("1 of the pending ones belongs to a piece on which the work stopped.");
  await expect(read.getByRole("link", { name: /Evidence/ })).toHaveAttribute("href", "/approvals/fx-approval-c9?client=fx-client-a");
  await expect(page.getByRole("button", { name: /Approve|Reject/ })).toHaveCount(0); // and nothing to decide
  await expect(page.getByTestId("approval-row")).toHaveCount(0);
  await expect(main).not.toContainText("an administrator of the client");
  await expect(main).not.toContainText("Nothing waits for a decision.");
  await page.goto("/approvals?tenant=fx-client-b");
  await expect(row).toContainText("Fixture Client B · nothing waits for a decision");
  await expect(row.getByRole("link")).toHaveCount(0);
  await page.goto("/approvals"); // no client named: every client at which something waits
  await expect(row).toHaveCount(1);
  await expect(row).toHaveAttribute("data-tenant", "fx-client-a");
  await expect(page.getByTestId("client-queue")).toHaveCount(0); // one client at a time
  expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
});

test("a client reviews from the list; the mark of a test piece stands once; a planned piece names its time and zone", async ({ page }) => {
  const base = m41Gets("editor");
  const items = (base["content/items"] as { items: Record<string, unknown>[] }).items;
  let at: string | null = "2026-12-24T09:30:00.000Z";
  await installM37(page, base, (c) => (c.path === "content/items" && c.search.includes("scheduled") ? { status: 200, body: { ...(base["content/items"] as object), items: [{ ...items[0], status: "scheduled", scheduled_at: at }], total: 1 } } : undefined));
  await serveMedia(page);
  await page.goto("/");
  const row = page.getByTestId("activity-review").getByTestId("content-row").first();
  await expect(row.locator(".mb")).toHaveCount(1);
  await expect(page.getByTestId("planned-time")).toHaveText(/24 Dec 2026, \d\d:\d\d (UTC|GMT.*|[A-Z]{2,5})$/);
  await row.getByTestId("content-quick").click();
  await expect(page.getByTestId("quick-view")).toBeVisible();
  at = null;
  await page.reload();
  await expect(page.getByTestId("planned-time")).toContainText("No time chosen yet");
});

test("a full calendar is never called empty: the start page counts it beside what has a publishing time", async ({ page }) => {
  const base = m41Gets("editor"), empty = { ...(base["content/items"] as object), items: [], total: 0 };
  const command_ = base["command-overview"] as { now: Record<string, number> };
  const entry = (status: string, publication_planned_for: string | null = null) => ({ entry_id: `fx-${status}`, status, publication_planned_for });
  const box = page.getByTestId("activity-scheduled"), strip = page.getByTestId("pulse-strip");
  const show = async (entries: unknown[] | null, as: "editor" | "viewer" = "editor") => {
    await page.unrouteAll({ behavior: "ignoreErrors" });
    const log = await installM37(page, { ...(as === "editor" ? base : m41Gets(as)), "command-overview": { ...command_, now: { ...command_.now, scheduled: 0 } }, brands: { items: [{ brand_id: "fx-brand-a", name: "Fixture Brand A" }], synthetic: true } },
      (c) => (c.path === "content/items" && c.search.includes("scheduled") ? { body: empty } : c.path === "calendar/entries" && entries ? { body: { items: entries, counts: {}, next_cursor: null } } : undefined));
    await page.goto("/");
    return log;
  };
  const log = await show([entry("APPROVED"), entry("AWAITING_APPROVAL"), entry("CANCELLED")]);
  await expect(box).toContainText("2 in the calendar for the next 7 days, none has a publishing time yet.");
  await expect(box.getByRole("link", { name: "2 in the calendar" })).toHaveAttribute("href", "/calendar");
  await expect(strip).toContainText("2 in the calendar, next 7 days");
  await expect(strip).toContainText("0 planned for publishing");
  const asked_ = asked(log.calls, "calendar/entries")[0];
  expect([asked_.brand_id, (Date.parse(asked_.end) - Date.parse(asked_.start)) / 86_400_000]).toEqual(["fx-brand-a", 6]); // the week the calendar opens with
  await show([entry("APPROVED", T), entry("PLANNED")]);
  await expect(box).toContainText("2 in the calendar for the next 7 days, 1 with a publishing time.");
  await show([]);
  await expect(box).toContainText("the calendar is empty for the next 7 days");
  await show(null); // it could not be read: nothing is said about it
  await expect(box).toContainText("No piece is planned for publishing yet.");
  await expect(strip).not.toContainText("in the calendar");
  const read = await show([entry("APPROVED")], "viewer"); // no calendar of theirs, so none is asked for
  await expect(box).toContainText("No piece is planned for publishing yet.");
  expect(asked(read.calls, "calendar/entries")).toEqual([]);
});

test("the platform team reads its work first and is not asked about clients it may not list", async ({ page }) => {
  const log = await installM37(page, m41Gets("admin", { "portal/me": operator }));
  await page.goto("/");
  await expect(page.getByTestId("portal-label")).toHaveText("Team");
  await expect(page.getByTestId("command-home")).toHaveAttribute("data-view", "team");
  await expect(page.locator("h1")).toHaveText("Today's work");
  await expect(page.getByTestId("scope-client")).toHaveCount(0);
  expect(await page.locator("[data-area]").evaluateAll((l) => l.map((x) => x.getAttribute("data-area")).slice(0, 4))).toEqual(["overview", "live", "decisions", "incidents"]);
  expect(asked(log.calls, "command-overview").every((q) => !("tenant_id" in q))).toBe(true);
});

test("a client's performance: figures with their change, channels that open their pieces, no form unasked", async ({ page }) => {
  const log = await installM37(page, m41Gets("editor"));
  await page.goto("/analytics");
  const own = page.getByTestId("client-performance");
  await expect(own.getByRole("heading", { level: 1 })).toHaveText("Performance");
  await expect(page.getByTestId("figure-made")).toContainText("+50 % on the period before");
  await expect(page.getByTestId("figure-reach")).toHaveAttribute("data-measured", "false");
  await expect(page.getByTestId("performance-channels").getByRole("link", { name: "Instagram" })).toHaveAttribute("href", "/content?platform=instagram");
  await expect(page.getByTestId("performance-channels")).not.toContainText("Telegram"); // no account and no piece
  await expect(own).not.toContainText(/fx-|W\d\d|agent/);
  await page.getByTestId("scope-days-30").click();
  await expect.poll(() => asked(log.calls, "command-overview").at(-1)).toEqual({ days: "30" });
  await expect(page.getByTestId("performance-by-hand")).not.toHaveAttribute("open");
});

test("a client's channels say what each account is and what it needs; a test connection is never a real one", async ({ page }) => {
  await installM37(page, m41Gets("editor"));
  await page.goto("/platforms");
  const own = page.getByTestId("client-channels");
  await expect(own.getByTestId("channel-state")).toHaveText(["Not connected", "Not available yet"]);
  await expect(own.getByTestId("channels")).toContainText("planning works without it");
  await expect(page.getByTestId("platforms-connect")).toHaveAttribute("href", "/workspace?tab=connections");
  await expect(own).not.toContainText(/vault|credential|synthetic/i);
});

test("a client's own organization page has no second copy of the menu; an old link still opens its section", async ({ page }) => {
  await installM37(page, m41Gets("editor"));
  await page.goto("/workspace");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Brand & account");
  await expect(page.getByTestId("ws-own")).toContainText("Fixture Brand A");
  await expect(page.getByTestId("ws-own")).not.toContainText(/fx-client|pending owner/);
  await expect(page.getByTestId("ws-tab-analytics")).toHaveCount(0);
  await expect(page.getByTestId("ws-tab-properties")).toHaveText("Properties"); // the own places are found without an address typed by hand
  await page.goto("/workspace?tab=media");
  await expect(page.getByTestId("ws-tab-media")).toHaveAttribute("aria-selected", "true");
});

test("a client's runs are named in words, without codes of workflows and agents", async ({ page }) => {
  await installM37(page, m41Gets("editor", { executions: { counts: [], next_cursor: null, items: [{ kind: "production", id: RUN, title: "Budgeting basics", state: "failed", brand_id: "fx-brand-a", created_at: "2026-12-20T10:00:00.000Z", updated_at: "2026-12-20T10:01:00.000Z", duration_ms: 60000, origin: "simulated", published_externally: false, workflow: "W06", trigger: "manual", attempt: 1, test_run: false, stalled: false, error_code: "RENDER_FAILED", parent: null }] } }));
  await page.goto("/executions");
  const row = page.getByTestId("ex-row");
  await expect(row).toContainText("Started by hand");
  await expect(row).toContainText("Fixture Brand A");
  await expect(row).not.toContainText(/W06|RENDER_FAILED|fx-/);
  await expect(page.getByTestId("ex-workflow")).toHaveCount(0);
  await expect(page.getByTestId("ex-role")).toHaveCount(0);
});

test("the page of figures stays the analysts' one for the platform", async ({ page }) => {
  await installM37(page, m41Gets("admin"));
  await page.goto("/analytics");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByTestId("client-performance")).toHaveCount(0);
});

test("a client's start page names no supplier, no other client and no setting of the platform", async ({ page }) => {
  const log = await installM37(page, m41Gets("editor"));
  await serveMedia(page);
  await page.goto("/");
  await expect(page.getByTestId("client-home")).toBeVisible();
  await expect(page.getByTestId("figure-made")).toContainText("6");
  await expect(page.locator("main")).not.toContainText(/heygen|eleven ?labs|openai|cloudinary|watchdog|Fixture Client B/i);
  expect(log.calls.some((c) => c.path.startsWith("platform/") || c.path.startsWith("watchdog") || c.path.startsWith("providers"))).toBe(false);
  expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
});

test.describe("the shell", () => {
  test("search finds pages, clients and pieces and opens them with the keyboard", async ({ page }) => {
    await installM37(page, m41Gets("admin"));
    await page.goto("/");
    await expect(page.getByTestId("portal-label")).toBeVisible();
    await page.keyboard.press("Control+k");
    await expect(page.getByTestId("find-input")).toBeFocused();
    await page.getByTestId("find-input").fill("budgeting");
    await expect(page.getByTestId("find-hit").filter({ hasText: "Budgeting basics" })).toBeVisible();
    await page.getByTestId("find-input").fill("calendar");
    await expect(page.getByTestId("find-hit").first()).toContainText("Calendar");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/calendar$/);
    await page.getByTestId("find-open").click();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("find")).toHaveCount(0);
  });

  test("where a page stands, and the way back", async ({ page }) => {
    await installM37(page, m41Gets("editor"));
    await serveMedia(page);
    await page.goto(`/content/${CID}`);
    await expect(page.getByTestId("trail")).toContainText("Fixture Brand A");
    await expect(page.getByTestId("trail").locator('[data-level="platform"]')).toContainText("Instagram");
    await expect(page.getByTestId("trail").locator('[aria-current="page"]')).toHaveAttribute("data-level", "task"); // the piece itself, after the list it belongs to
    await page.getByTestId("trail-back").click();
    await expect(page).toHaveURL(/\/content$/);
  });

  test("the state of the system is one element with its details; a wrong safety setting is said in it", async ({ page }) => {
    const gets = m41Gets("admin");
    await installM37(page, gets);
    await page.goto("/");
    const box = page.getByTestId("safety-banner");
    await expect(box).toHaveJSProperty("open", false);
    await page.getByTestId("health-indicator").click();
    await expect(box.getByText("Automatic publishing")).toBeVisible();
    await expect(box.getByText("Paid AI services")).toContainText("off");
    await expect(box).not.toContainText("₹"); // no fixed amount; what was spent comes from the records, or it says so
    await expect(page.getByTestId("state-spent")).toContainText("could not be read");
    await installM37(page, { ...gets, "system/health": { ...(gets["system/health"] as Record<string, unknown>), paid_usage: true } });
    await page.goto("/content");
    await expect(page.getByTestId("health-indicator")).toContainText("Safety setting differs");
    await expect(box).toHaveJSProperty("open", true);
    await expect(box.getByText("Paid AI services")).toContainText("on"); // the answer of the server, not a sentence of the page
  });

  for (const [w, h] of [[360, 740], [390, 844], [415, 900], [720, 900], [840, 900], [844, 390], [1024, 768], [1280, 800], [1530, 900], [1920, 1080]] as const) {
    test(`start pages fit ${w} x ${h}, with long names`, async ({ page }) => {
      await page.setViewportSize({ width: w, height: h });
      const long = "A very long name of a brand that somebody typed without a break Donaudampfschifffahrtsgesellschaftskapitaen";
      const o = command(true) as { brands: Record<string, unknown>[] };
      await installM37(page, m41Gets("admin", { "command-overview": { ...o, brands: o.brands.map((b) => ({ ...b, brand_name: long, client_name: long })) }, "watchdog/state": watchdog({ open_incidents: THREE }) }), signedIn);
      // the widest common font: what fits with it fits on every computer
      await page.addInitScript(() => addEventListener("DOMContentLoaded", () => { const s = document.createElement("style"); s.textContent = "*{font-family:'DejaVu Sans',Verdana,sans-serif!important}"; document.head.append(s); }));
      await page.goto("/");
      await expect(page.getByTestId("brand-health-row").first()).toBeVisible();
      expect(await wide(page)).toBeLessThanOrEqual(0);
      await expect(page.getByTestId("bottom-nav")).toBeVisible({ visible: w <= 840 });
      // everything in the top bar can be reached, also the way out beside three incidents
      await expect(page.getByTestId("health-indicator")).toHaveAccessibleName(/^3 incidents open$/);
      const out = page.getByTestId("shell-sign-out");
      await expect(out).toHaveText("Sign out");
      const place = await out.evaluate((e) => { const b = e.getBoundingClientRect(); return { right: b.right, whole: e.scrollWidth <= e.clientWidth, hit: document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2) === e }; });
      expect(place.right).toBeLessThanOrEqual(w);
      expect({ whole: place.whole, hit: place.hit }).toEqual({ whole: true, hit: true });
      const small = await page.locator(".bottom-nav a:visible, .bottom-nav button:visible, main .btn:visible, main select:visible, .segments button:visible").evaluateAll((l) => l.filter((e) => e.getBoundingClientRect().height < 24).map((e) => e.outerHTML.slice(0, 80)));
      expect(small).toEqual([]);
    });
  }
});

test("with the keyboard alone: past the menu, to the piece that waits, open it, close it, and stand where one was", async ({ page }) => {
  await installM37(page, m41Gets("editor"));
  await serveMedia(page);
  await page.goto("/");
  const review = page.getByTestId("activity-review").getByTestId("content-quick").first();
  await expect(review).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.locator(".skip-link")).toBeFocused();
  await page.keyboard.press("Enter");
  for (let i = 0; i < 40 && !(await review.evaluate((e) => e === document.activeElement)); i++) await page.keyboard.press("Tab");
  await expect(review).toBeFocused();
  // the place where one stands can be seen
  expect(await review.evaluate((e) => { const s = getComputedStyle(e); return (s.outlineStyle !== "none" && parseFloat(s.outlineWidth) >= 2) || s.boxShadow !== "none"; })).toBe(true);
  await page.keyboard.press("Enter");
  const view = page.getByTestId("quick-view");
  await expect(view).toBeVisible();
  await expect.poll(() => view.evaluate((e) => e.contains(document.activeElement))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(view).toHaveCount(0);
  await expect(review).toBeFocused();
});

for (const width of [1440, 390]) {
  test(`sixty brands stay readable at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    const o = command(true) as { brands: Record<string, unknown>[] };
    const brands = Array.from({ length: 60 }, (_, i) => ({ ...o.brands[0], brand_id: `fx-many-${i}`, brand_name: `Brand number ${i + 1}` }));
    const parts = brands.map((b, i) => ({ accounts: null, at: "2026-12-21T10:00:00.000Z", id: b.brand_id, kind: "brand", made: 60 - i, name: b.brand_name, running: 0, status: null, status_label: null, stuck: 0, tenant_id: "fx-client-a", test_fixture: false, waiting: 0 }));
    await installM37(page, m41Gets("admin", { "command-overview": { ...o, brands, brands_total: 60 } }), (c) => (c.path === "universe" ? { status: 200, body: { days: 7, level: "brand", parts, path: [{ id: null, kind: "all", name: null }, { id: "fx-client-a", kind: "client", name: "Fixture Client A" }], total: 60, truncated: false } } : undefined));
    await page.goto("/");
    await expect(page.getByTestId("brand-health-row").first()).toBeVisible();
    expect(await wide(page)).toBeLessThanOrEqual(0);
    await page.goto("/universe?client=fx-client-a");
    await expect(page.getByRole("link", { name: "Brand number 50" })).toBeVisible();
    expect(await wide(page)).toBeLessThanOrEqual(0);
    await page.getByTestId("universe-all").click(); // the list names all, the map the first ones
    await expect(page.getByRole("link", { name: "Brand number 60" })).toBeVisible();
    expect(await wide(page)).toBeLessThanOrEqual(0);
  });
}

test.describe("the activity history", () => {
  test("names person, action and time; person and days are asked of the server", async ({ page }) => {
    const log = await installM37(page, m41Gets("admin"));
    await page.goto("/activity");
    const rows = page.getByTestId("activity-row");
    await expect(rows).toHaveCount(3);
    await expect(page.getByTestId("activity-page")).toContainText("3 entries");
    await page.getByTestId("activity-person").selectOption("fx-approver");
    await expect.poll(() => asked(log.calls, "activity").at(-1)?.actor).toBe("fx-approver");
    await page.getByTestId("activity-technical").check();
    await expect.poll(() => asked(log.calls, "activity").at(-1)?.technical).toBe("true");
  });

  test("a client reads its own updates without technical entries; nothing done is said", async ({ page }) => {
    await installM37(page, m41Gets("viewer", { activity: activity({ items: [], people: [], total: 0 }) }));
    await page.goto("/activity");
    await expect(page.locator("h1")).toHaveText("Updates");
    await expect(page.getByTestId("activity-none")).toBeVisible();
    await expect(page.getByTestId("activity-technical")).toHaveCount(0);
  });

  test("a failure is shown as one", async ({ page }) => {
    await installM37(page, m41Gets("admin"), (c) => (c.path === "activity" ? err(500, "INTERNAL", "fixture failure") : undefined));
    await page.goto("/activity");
    await expect(page.getByTestId("activity-state")).toContainText("fixture failure");
  });
});

test("a piece that stopped is opened from the queue", async ({ page }) => {
  await installM37(page, m41Gets("admin"));
  await page.goto("/");
  await expect(page.getByTestId("decision-item").first().getByRole("link")).toHaveAttribute("href", `/content/${CID2}?tenant=fx-client-a`);
});

test("a run with a broken order of steps fails safe: no picture, no success, no action, and it says what is wrong", async ({ page }) => {
  const step = (id: string) => ({ assets: 0, child: null, duration_ms: 5, finished_at: T, group: null, id, kind: "script", label: `Step ${id}`, origin: "simulated", position: null, reason: null, started_at: T, state: "completed", sub: null });
  const graph = (edges: string[]) => ({
    attempt: 1, automation_id: null, brand_id: "fx-brand-a", client_view: false, content_id: CID, correlation_id: null, costs_visible: false, created_at: T, current: [], duration_ms: 10, edges: edges.map((x) => ({ source: x[0], target: x[1], state: "taken" })),
    error_code: null, files: [], id: RUN, kind: "production", media_status: null, moving: false, next: [], nodes: ["a", "b", "c"].map(step), origin: "simulated", parent: null, production_run_id: RUN, revision: "r1", stalled: false, started_by: null,
    state: "waiting_approval", tenant_id: "fx-client-a", test_run: false, timeline: [], title: "Fixture run", totals: null, updated_at: T, workflow: null,
  });
  let edges = ["ab", "bc", "ca"];
  const log = await installM37(page, m41Gets("approver"), (c) => (c.path === `executions/production/${RUN}/graph` ? { body: graph(edges) } : undefined));
  await page.goto(`/executions/production/${RUN}`);
  const broken = page.getByTestId("execution-broken");
  await expect(broken).toContainText("wait for each other in a circle");
  await expect(broken.getByTestId("broken-step")).toHaveCount(3);
  await expect(page.getByTestId("execution")).toHaveCount(0);
  await expect(broken.getByRole("button")).toHaveText(["Load again"]);
  edges = ["ab", "bc"]; // the next answer is sound again
  await broken.getByRole("button", { name: "Load again" }).click();
  await expect(page.getByTestId("execution")).toBeVisible();
  expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
});

test("the run of an edited piece opens; a time in another form still shows nothing instead of something wrong", async ({ page }) => {
  let ended = "2026-12-27T00:49:15.371263+00:00"; // as an older record holds it; the server brings it into the one form
  const step = (id: string, held = false) => ({ assets: 0, attempts: null, child: null, cost_microcredits: null, duration_ms: null, finished_at: held ? ended : T, group: null, id, kind: "script", label: `Step ${id}`, made_with: null, origin: "simulated", position: null, preview_sha256: null, reason: held ? "a person edited this piece; version 2 replaces it" : null, started_at: held ? null : T, state: held ? "held" : "completed", sub: null });
  await installM37(page, m41Gets("approver"), (c) => (c.path === `executions/production/${RUN}/graph` ? { body: {
    attempt: 1, automation_id: null, brand_id: "fx-brand-a", client_view: false, content_id: CID, correlation_id: null, costs_visible: false, created_at: T, current: [], duration_ms: 10, edges: [{ source: "a", target: "b", state: "idle" }],
    error_code: null, files: [], id: RUN, kind: "production", media_status: null, moving: false, next: [], nodes: [step("a"), step("b", true)], origin: "simulated", parent: null, production_run_id: RUN, revision: "r1", stalled: false, started_by: null,
    state: "cancelled", tenant_id: "fx-client-a", test_run: false, timeline: [], title: "Edited piece", totals: null, updated_at: T, workflow: null,
  } } : undefined));
  await page.goto(`/executions/production/${RUN}`);
  await expect(page.locator("main")).toContainText("The answer cannot be shown");
  await expect(page.getByTestId("execution")).toHaveCount(0);
  ended = "2026-12-27T00:49:15.371Z";
  await page.reload();
  await expect(page.getByTestId("execution")).toContainText("Edited piece");
  await expect(page.locator("main")).not.toContainText("cannot be shown");
});

test.describe("the own account", () => {
  test("the own name is changed, a refusal is no success, and what is stored stands after a reload", async ({ page }) => {
    const base = m41Gets("editor")["me/profile"] as Record<string, unknown>;
    let stored = base;
    let taken = true;
    const log = await installM37(page, m41Gets("editor"), (c) => {
      if (c.path !== "me/profile") return undefined;
      if (c.method === "GET") return { body: stored };
      if (taken) return err(409, "NAME_TAKEN", "Another person of your client has this name.");
      stored = { ...base, display_name: (c.body as { display_name: string }).display_name, version: 4 };
      return { body: stored };
    });
    await page.goto("/session");
    const own = page.getByTestId("own-profile");
    await expect(page.getByTestId("own-name")).toHaveText("Fixture Editor");
    await expect(page.getByTestId("own-brands")).toHaveText("All brands: Fixture Brand A");
    await expect(page.getByTestId("own-name-save")).toBeDisabled(); // nothing to store yet
    await own.getByLabel("Name that others see").fill("Fixture Person");
    await page.getByTestId("own-name-save").click();
    await expect(page.getByTestId("own-name-error")).toContainText("Another person of your client has this name.");
    await expect(page.getByTestId("own-name-done")).toHaveCount(0);
    await expect(own.getByLabel("Name that others see")).toHaveValue("Fixture Person"); // what was typed is not lost
    taken = false;
    await page.getByTestId("own-name-save").click();
    await expect(page.getByTestId("own-name-done")).toContainText("Fixture Person");
    expect(log.calls.filter((c) => c.method === "PUT").at(-1)?.body).toEqual({ display_name: "Fixture Person", expected_version: 3 });
    await page.reload();
    await expect(page.getByTestId("own-name")).toHaveText("Fixture Person");
  });

  test("an account without an entry says why its name cannot be changed", async ({ page }) => {
    await installM37(page, m41Gets("admin"));
    await page.goto("/session");
    await expect(page.getByTestId("own-name")).toHaveText("not entered");
    await expect(page.getByTestId("own-name-why")).toContainText("not in the team list");
    await expect(page.getByTestId("own-name-save")).toHaveCount(0);
  });
});

test("the old list of runs leads to the one with a search", async ({ page }) => {
  await installM37(page, m41Gets("admin"));
  await page.goto("/workflows");
  await expect(page).toHaveURL(/\/executions$/);
});

test("what was made in a period is asked for that period and the one before it", async ({ page }) => {
  const log = await installM37(page, m41Gets("admin"), (c) => {
    const q = new URLSearchParams(c.search);
    if (c.path !== "content/items" || !q.get("created_from")) return undefined;
    const current = q.get("created_to")! > new Date().toISOString().slice(0, 10);
    return { body: list([], { status_counts: statusCounts(current ? { awaiting_approval: 2, failed: 1 } : { awaiting_approval: 5 }) }) };
  });
  await page.goto("/analytics");
  await expect(page.getByTestId("period-all")).toContainText("3");
  await expect(page.getByRole("heading", { name: "What was made" })).toHaveCount(1);
  await expect(page.getByTestId("period-all")).toContainText("2 fewer than in the 7 days before");
  await expect(page.getByTestId("period-stopped")).toContainText("1 more than in the 7 days before");
  await page.getByTestId("period-30").click();
  await expect(page.getByTestId("period-all")).toContainText("the 30 days before");
  const days = asked(log.calls, "content/items").filter((q) => q.created_from).map((q) => (Date.parse(q.created_to) - Date.parse(q.created_from)) / 86_400_000);
  expect([...new Set(days)]).toEqual([7, 30]);
});

test("while nothing is published, the ready pieces stand there with what each of them needs next", async ({ page }) => {
  const ready = summary({ status: "approved", status_label: "Approved", required_action: "Choose the time when it is published.", title: "A ready piece" });
  await installM37(page, m41Gets("editor"), (c) => (c.path === "content/items" ? { body: list(new URLSearchParams(c.search).getAll("status").includes("approved") ? [ready] : []) } : undefined));
  await page.goto("/content/published");
  await expect(page.getByTestId("ready-row")).toHaveCount(1);
  await expect(page.getByTestId("ready-row")).toContainText("Choose the time when it is published.");
  await expect(page.getByTestId("ready-row").getByRole("link", { name: "A ready piece" })).toHaveAttribute("href", `/content/${CID}`);
});

test.describe("the header and the menu while the server has not answered yet", () => {
  test("from page to page the known person and menu stay; what the page shows still waits for the server", async ({ page }) => {
    await installM37(page, m41Gets("admin"), signedIn);
    await page.goto("/");
    await expect(page.getByTestId("shell-sign-out")).toBeEnabled();
    await expect(page.getByTestId("portal-label")).toHaveAttribute("data-view", "owner");
    const name = await page.getByTestId("operator-profile").locator(".profile-name").textContent();
    let go: () => void = () => undefined;
    const held = new Promise<void>((r) => (go = r));
    await page.route(/\/api\/(auth\/session|sandbox\/portal\/me|sandbox\/context)/, async (r) => (await held, r.fallback()));
    await page.goto("/platform");
    await expect(page.getByTestId("operator-profile").locator(".profile-name")).toHaveText(name!);
    await expect(page.getByTestId("portal-label")).toHaveAttribute("data-view", "owner");
    await expect(page.getByText("Loading the menu")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Sign out" })).toBeDisabled();
    await expect(page.getByTestId("command-home")).toHaveCount(0);
    await page.goto("/spending"); // the path and the tabs of the known person stand there too, so nothing jumps later
    await expect(page.getByTestId("trail")).toBeVisible();
    await expect(page.getByTestId("page-tabs").getByRole("link", { name: "What is allowed" })).toHaveAttribute("aria-current", "page");
    go();
    await expect(page.getByTestId("shell-sign-out")).toBeEnabled();
  });

  test("a client's answer replaces the menu of the administrator who was here before", async ({ page }) => {
    await installM37(page, m41Gets("admin"), signedIn);
    await page.goto("/");
    await expect(page.getByTestId("portal-label")).toHaveAttribute("data-view", "owner");
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await installM37(page, m41Gets("editor"));
    await page.goto("/");
    await expect(page.getByTestId("portal-label")).toHaveAttribute("data-portal", "client");
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await installM37(page, {});
    await page.goto("/content");
    await expect(page.getByTestId("portal-label")).toHaveCount(0);
    expect(await page.evaluate(() => sessionStorage.getItem("bn_kept:who"))).toBeNull();
  });

  for (const path of ["/auth/callback", "/sign-in"])
    test(`${path} names nobody and has no menu while nobody is signed in`, async ({ page }) => {
      await installM37(page, m41Gets("editor")); // a development computer answers with its own account
      await page.goto(path);
      await expect(page.getByTestId("health-indicator")).toBeVisible();
      await page.waitForTimeout(500);
      await expect(page.getByTestId("operator-profile")).toHaveCount(0);
      await expect(page.getByTestId("portal-label")).toHaveCount(0);
      await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link")).toHaveCount(0);
    });
});

test("the content of an entry is made by choosing it from the calendar, not by typing its number", async ({ page }) => {
  const entry = (id: string, status: string, topic: string) => ({ entry_id: id, brand_id: "fx-brand-a", channel_id: "fx-ch", platform: "youtube", format: "youtube_short", topic, status, planned_date: "2026-12-30", version: 1 });
  const log = await installM37(page, m41Gets("editor"), (c) =>
    c.path === "calendar/entries" ? { body: { counts: {}, items: [entry("cal-1", "PLANNED", "First topic"), entry("cal-2", "REJECTED", "Second topic"), entry("cal-3", "APPROVED", "Third topic")] } }
    : c.path === "pipeline/runs" && c.method === "GET" ? { body: { items: [], next_cursor: null, synthetic: true } }
    : c.path === "brands" ? { body: { items: [{ brand_id: "fx-brand-a", name: "Fixture Brand A", tenant_id: "fx-client-a" }], synthetic: true } }
    : c.method === "POST" ? err(409, "ILLEGAL_TRANSITION", "The entry was changed in the meantime.") : undefined);
  await page.goto("/pipeline");
  const choose = page.getByTestId("w06-entry");
  await expect(choose.getByRole("option")).toHaveText(["Choose an entry", /First topic$/, /Second topic \(sent back\)$/]);
  await expect(page.getByTestId("w06-submit")).toBeDisabled();
  await choose.selectOption("cal-1");
  await page.getByTestId("w06-submit").click();
  await expect(page.getByTestId("w06-form")).toContainText("The entry was changed in the meantime.");
  expect(log.calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([{ brand_id: "fx-brand-a", entry_id: "cal-1" }]);
});
