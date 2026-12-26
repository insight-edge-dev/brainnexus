/**
 * Mission 45: the shell and the start pages against the hermetic fixture backend: whose menu it is, the bar at the
 * bottom of a phone, search, where a page stands, the one element for the state of the system, the overview of the owner
 * and of the team, the activity history, and a choice of client and days that stays from page to page.
 */
import { expect, test, type Page } from "@playwright/test";
import { T, err, installM37, type Call } from "./fixtures/m37-backend";
import { CID, CID2, RUN, activity, command, m41Gets, portalMe, serveMedia } from "./fixtures/m41-backend";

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
    await expect(queue.nth(1).getByRole("link", { name: "Review and decide" })).toHaveAttribute("href", `/content/${CID}?tenant=fx-client-a`);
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
    await installM37(page, { ...gets, "system/health": { ...(gets["system/health"] as Record<string, unknown>), paid_usage: true } });
    await page.goto("/content");
    await expect(page.getByTestId("health-indicator")).toContainText("Safety setting differs");
    await expect(box).toHaveJSProperty("open", true);
  });

  for (const [w, h] of [[360, 740], [390, 844], [415, 900], [720, 900], [840, 900], [844, 390], [1024, 768], [1280, 800], [1530, 900], [1920, 1080]] as const) {
    test(`start pages fit ${w} x ${h}, with long names`, async ({ page }) => {
      await page.setViewportSize({ width: w, height: h });
      const long = "A very long name of a brand that somebody typed without a break Donaudampfschifffahrtsgesellschaftskapitaen";
      const o = command(true) as { brands: Record<string, unknown>[] };
      await installM37(page, m41Gets("admin", { "command-overview": { ...o, brands: o.brands.map((b) => ({ ...b, brand_name: long, client_name: long })) } }));
      await page.goto("/");
      await expect(page.getByTestId("brand-health-row").first()).toBeVisible();
      expect(await wide(page)).toBeLessThanOrEqual(0);
      await expect(page.getByTestId("bottom-nav")).toBeVisible({ visible: w <= 840 });
      const small = await page.locator(".bottom-nav a:visible, .bottom-nav button:visible, main .btn:visible, main select:visible, .segments button:visible").evaluateAll((l) => l.filter((e) => e.getBoundingClientRect().height < 24).map((e) => e.outerHTML.slice(0, 80)));
      expect(small).toEqual([]);
    });
  }
});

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
