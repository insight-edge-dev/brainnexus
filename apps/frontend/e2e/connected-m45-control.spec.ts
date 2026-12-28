/**
 * Mission 45: a person takes the work over. Stops, one piece by hand, one decision, the map of the work, what is on hold,
 * incidents and the number of pieces at the same time. Fixture backend: the rules themselves are tested in apps/backend.
 * These tests hold the pages to it: what is old or not known never looks good, nobody is offered a step they may not
 * take, and a success is said only after the server stored it.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { err, installM37, posts, type Handler } from "./fixtures/m37-backend";
import { baseFixtures } from "./fixtures/connected-backend";
import { CID, m41Gets, portalMe, serveMedia } from "./fixtures/m41-backend";
import * as w from "./fixtures/work";

const SHOTS = process.env.BN_E2E_SHOTS; // a folder: keep pictures of the pages for a look by a person
type Kind = Parameters<typeof m41Gets>[0];
const open = async (page: Page, kind: Kind, path: string, over: Record<string, unknown> = {}, handler?: Handler) => {
  const log = await installM37(page, m41Gets(kind, over), handler);
  await serveMedia(page);
  await page.goto(path);
  return log;
};
async function say(page: Page, dialog: string, words: string) {
  await page.getByTestId(`${dialog}-reason`).fill(words);
  await page.getByTestId(`${dialog}-submit`).click();
}
async function fits(page: Page, name: string) {
  for (const [width, height] of [[1920, 1080], [1440, 900], [1366, 768], [1024, 768], [768, 1024], [390, 844]] as const) {
    await page.setViewportSize({ width, height });
    const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(over, `${name} at ${width}: the page scrolls sideways`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}-${width}.png`, fullPage: true });
  }
  await usable(page, name);
}
/** What a person never has to read. */
const CODES = /\b(backend|sandbox|POST|R-\d{2}|C-?\d{3}|W\d{2}|tenant)\b/;

// ---- the map ------------------------------------------------------------------------------------------------------------
const P = (n: number) => [
  { id: "agency", label: "All clients", level: "agency" }, { id: "fx-client-a", label: "Fixture Client A", level: "client" }, { id: "fx-brand-a", label: "Fixture Brand A", level: "brand" },
  { id: "fx-property-a1", label: "Fixture Property", level: "property" }, { id: "instagram", label: "Instagram", level: "platform" }, { id: "A20", label: "Visual Design Agent", level: "role" }, { id: "fx-auto-1", label: "Fixture automation", level: "automation" }, { id: CID, label: "Budgeting basics (fixture)", level: "piece" },
].slice(0, n);
const PLATFORM = { ...w.node("platform", "instagram", "Instagram", "unknown", { silent: 1 }), accounts: 1 };
const TOP = w.map({
  advice: { headline: "Look at Fixture Client B first", may_go_on: false, text: "One piece failed there." }, children: [w.node("client", "fx-client-b", "Fixture Client B", "wrong", { wrong: 1 }), w.node("client", "fx-client-a", "Fixture Client A", "ok", { published: 2 }), w.node("client", "fx-client-c", "Fixture Client C", "stopped", { wrong: 1 }, { standing: "suspended" })],
  counts: { ...w.zero, wrong: 1, published: 2 }, last_news: w.WT, platforms: [PLATFORM, { ...w.node("platform", "youtube", "YouTube"), accounts: null }], state: "wrong",
  alerts: { items: [w.mapAlert({ link: "/platform/guardian/providers", seen: true, title: "Fixture provider refuses orders" }), w.mapAlert({ kind: "incident", ref: "00000000-0000-4000-8000-000000000701", severity: "warning", state: "repaired", title: "Fixture images failed" })], serious: 1, total: 9 },
  money: { estimated_microcredits: null, real_requests: 2, requests_without_cost: 1, runs: 1, runs_without_estimate: 1, used_microcredits: 40_000 }, plan: [{ accepted: 1, approved: 1, brand_id: "fx-brand-a", brand_name: "Fixture Brand A", live: 0, planned: null, proposed: 2, staged: 1 }],
});
const LEVELS = ["client", "brand", "property", "platform", "role", "automation", "piece"] as const;
const PIECE_LEVEL = w.map({
  below: null, level: "piece", path: P(8), state: "person", advice: { headline: "A person has to look at it", may_go_on: false, text: "" }, counts: { ...w.zero, person: 1 },
  piece: {
    approval_id: "fx-approval-c1", broken: null, content_id: CID, costs_visible: true, people: [{ part: "Started by", who: "Fixture Editor" }, { part: "Takes care of it", who: "Fixture Second" }], execution: null, reason: "The evidence for one claim is missing.", required_action: "a person resolves the hold", status: "held", status_label: "Held", version: 1,
    requests: [{ at: w.WT, cost_microcredits: null, model: null, note: null, provider: "openai", real: true, reserved_microcredits: 90_000, state: "succeeded", what: "image" }], steps: [{ at: w.WT, key: "research", label: "Research", reason: "", status: "PASS" }, { at: null, key: "claims", label: "Claims", reason: "One source is missing", status: "HELD" }],
  },
});
/** The level that the address asks for, with one child on the way down. */
const walk: Handler = (c) => {
  if (c.path !== "work/map") return undefined;
  const q = new URLSearchParams(c.search);
  const deep = ["tenant_id", "brand_id", "property_id", "platform", "role", "automation_id", "content_id"].filter((k) => q.get(k)).length;
  if (deep === 0) return { body: TOP };
  if (deep === 7) return { body: PIECE_LEVEL };
  const next = P(8)[deep + 1];
  return { body: w.map({ below: LEVELS[deep], level: LEVELS[deep - 1], path: P(deep + 1), state: "person", children: [w.node(next.level, next.id, next.label, "person", { person: 1 })], counts: { ...w.zero, person: 1 }, last_news: w.WT }) };
};

test("an address with a brand and no client, as another page leaves it, opens the map of all clients", async ({ page }) => {
  const log = await open(page, "admin", "/platform?brand=fx-brand-a", {}, walk);
  await expect(page.getByTestId("work-map").getByTestId("map-child").first()).toHaveAttribute("data-id", "fx-client-b");
  await page.goto("/platform?tenant=fx-client-a&brand=fx-brand-a");
  await expect(page.getByTestId("map-path")).toContainText("Fixture Brand A");
  const asked = log.calls.filter((c) => c.path === "work/map").map((c) => new URLSearchParams(c.search));
  expect(asked.filter((q) => q.get("brand_id") && !q.get("tenant_id"))).toEqual([]);
});

const BASIS = [
  { key: "search", label: "Search figures", state: "good", text: "1 source, all with figures that are recent enough.", at: w.WT, link: "/search-figures" },
  { key: "links", label: "Links and websites", state: "attention", text: "1 link does not work, posts with it wait.", at: w.WT, link: "/platform/guardian/links" },
  { key: "channels", label: "Connected channels", state: "unknown", text: "No channel is connected.", at: null, link: "/platform/guardian/connections" },
];
test("a client's place says what its work stands on, and what is not known does not look good", async ({ page }) => {
  await open(page, "admin", "/platform?client=fx-client-a", {}, (c) => (c.path === "work/map" ? { body: w.map({ below: "brand", level: "client", path: P(2), basis: BASIS }) } : undefined));
  const rows = page.getByTestId("map-basis-row");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toContainText("Good");
  await expect(rows.nth(1)).toContainText("Needs a person");
  await expect(rows.nth(1).getByRole("link")).toHaveAttribute("href", "/platform/guardian/links");
  await expect(rows.nth(2)).toContainText("Not known");
  await expect(rows.nth(2)).toContainText("no date");
  await expect(page.getByTestId("work-map")).not.toContainText(CODES);
  await fits(page, "map-basis");
});

test("the platform page leads from all clients down to one piece and its orders, and back up", async ({ page }) => {
  const log = await open(page, "admin", "/platform", {}, walk);
  const map = page.getByTestId("work-map");
  await expect(map.getByTestId("map-child").first()).toHaveAttribute("data-id", "fx-client-b"); // the one that needs somebody stands first
  await expect(map.getByTestId("map-child").last()).toContainText("Suspended"); // takes no part: last, and never in order
  await expect(map.getByTestId("map-advice")).toHaveAttribute("data-go", "false");
  await expect(map.locator('[data-platform="instagram"]')).toContainText("Not known"); // unknown never looks good
  await expect(map.getByTestId("map-money")).toContainText("1 order(s) whose cost is not reported");
  await expect(map.getByTestId("map-plan")).toContainText("nothing planned");
  const alerts = map.getByTestId("map-alert");
  await expect(alerts.first()).toContainText("seen, still open"); // having seen it is not the end of it
  await expect(alerts.first().getByRole("link", { name: "See the cause" })).toHaveAttribute("href", "/platform/guardian/providers");
  await expect(alerts.nth(1)).toContainText("waits for a second person");
  await expect(alerts.nth(1).getByRole("link", { name: "Open the incident" })).toHaveAttribute("href", /incidents\/.*client=fx-client-b/);
  await expect(map.getByTestId("map-alerts")).toContainText("7 more");
  await expect(map).not.toContainText(CODES);
  await fits(page, "map-top");
  await page.setViewportSize({ width: 1440, height: 900 });
  await map.getByTestId("map-child").nth(1).getByTestId("map-open").click();
  for (const level of LEVELS.slice(1)) {
    await expect(map.getByTestId("map-path").locator('[aria-current="location"]')).toContainText(P(8)[LEVELS.indexOf(level)].label);
    await map.getByTestId("map-open").click();
  }
  await expect(map.getByTestId("map-piece")).toContainText("The evidence for one claim is missing.");
  await expect(map.getByTestId("map-people")).toContainText("Fixture Second");
  await expect(map.getByTestId("map-requests")).toContainText("not known"); // a cost nobody reported is no zero
  await expect(page).toHaveURL(new RegExp(`piece=${CID}`));
  await fits(page, "map-piece");
  await page.goBack();
  await expect(map.getByTestId("map-piece")).toHaveCount(0);
  await map.getByTestId("map-up-client").click();
  await expect(map.getByTestId("map-path").locator("li")).toHaveCount(2);
  expect(log.external).toEqual([]);
});

test("the platform team goes from a subject to its clients, and the twelve kinds of demand say what nobody reported", async ({ page }) => {
  const S = { id: "00000000-0000-4000-8000-000000000901", label: "Bread for beginners", level: "subject" };
  const kinds = ["evergreen", "seasonal", "monthly_trends", "weekly_trends", "breaking_trends", "predictive", "adjacent_audiences", "general_mass", "underserved_questions", "community_led", "commercial_intent", "original_resources"].map((k, i) =>
    w.stream(k, `Fixture kind ${i + 1}`, i === 0 ? { found: 3, open: 2, pieces: 2, published: 1, practice: 1, figures: [{ how: "reported", results: 2, visits: 6 }, { how: "practice", results: 0, visits: 3 }], why: null } : {}));
  const log = await open(page, "admin", "/platform", {}, (c) => {
    if (c.path !== "work/map") return undefined;
    const q = new URLSearchParams(c.search);
    if (!q.get("subject")) return { body: { ...TOP, subjects: [w.node("subject", S.id, S.label, "wrong", { wrong: 1 }), w.node("subject", "-", "No subject chosen", "ok", { published: 2 })], streams: kinds } };
    const down = q.get("tenant_id") ? [{ id: "fx-client-a", label: "Fixture Client A", level: "client" }] : [];
    return { body: w.map({ level: down.length ? "client" : "subject", below: down.length ? "brand" : "client", path: [P(1)[0], S, ...down], children: [down.length ? w.node("brand", "fx-brand-a", "Fixture Brand A") : w.node("client", "fx-client-a", "Fixture Client A")], streams: kinds }) };
  });
  const map = page.getByTestId("work-map");
  await expect(map.getByTestId("map-stream")).toHaveCount(12);
  const first = map.getByTestId("map-stream").first();
  await expect(first).toContainText("6 visits, 2 results (reported by the website)");
  await expect(first).toContainText("3 visits, 0 results (practice, not real)"); // never one sum
  await expect(first).toContainText("1 from test material");
  await expect(map.locator('[data-reported="false"]')).toHaveCount(11);
  await expect(map.getByTestId("map-stream").nth(1)).toContainText("Not reported. No research has found an opportunity of this kind.");
  await expect(map.getByTestId("map-stream").nth(1)).not.toContainText(/\b0\b/); // what nobody reported is no zero
  await expect(map).not.toContainText(CODES);
  await fits(page, "map-streams");
  await map.getByTestId("map-subject-open").first().click();
  await expect(map.getByTestId("map-path").locator('[aria-current="location"]')).toContainText("Bread for beginners");
  await expect(map.getByTestId("map-subject")).toHaveCount(0);
  await map.getByTestId("map-open").click();
  await expect(map.getByTestId("map-path").locator("li")).toHaveCount(3);
  await expect(page).toHaveURL(/subject=.*client=fx-client-a/);
  await map.getByTestId("map-up-subject").click();
  await expect(map.getByTestId("map-path").locator("li")).toHaveCount(2);
  const asked = log.calls.filter((c) => c.path === "work/map").map((c) => new URLSearchParams(c.search));
  expect(asked.some((q) => q.get("subject") === S.id && q.get("tenant_id") === "fx-client-a")).toBe(true);
});

test("a platform chosen for all clients shows the clients that have work there", async ({ page }) => {
  const log = await open(page, "admin", "/platform", {}, (c, r) => (c.path === "work/map" && new URLSearchParams(c.search).get("platform") === "youtube" && !new URLSearchParams(c.search).get("tenant_id")
    ? { body: w.map({ level: "platform", below: "client", path: [P(1)[0], { id: "youtube", label: "YouTube", level: "platform" }], children: [w.node("client", "fx-client-a", "Fixture Client A")] }) } : walk(c, r)));
  const map = page.getByTestId("work-map");
  await map.locator('[data-platform="youtube"]').click();
  await expect(map.getByTestId("map-path").locator('[aria-current="location"]')).toContainText("YouTube");
  await expect(map.getByTestId("map-child")).toHaveCount(1);
  expect(log.external).toEqual([]);
});

test("when the map cannot be read again it is old: nothing on it counts as current", async ({ page }) => {
  let down = false;
  await open(page, "admin", "/platform", {}, (c, r) => (c.path === "work/map" && down ? err(503, "SERVICE_UNAVAILABLE", "fixture outage") : walk(c, r)));
  await expect(page.getByTestId("map-child")).toHaveCount(3);
  down = true;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.getByTestId("map-lost")).toBeVisible();
  await expect(page.getByTestId("map-advice")).toHaveText("Read again before you decide anything");
  for (const s of await page.getByTestId("map-state").all()) await expect(s).toHaveAttribute("data-state", "old");
  await expect(page.getByTestId("work-map").locator(".badge-ok")).toHaveCount(0);
  down = false;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.getByTestId("map-lost")).toHaveCount(0);
});

test("every figure of the platform says what it counts and opens its records", async ({ page }) => {
  await open(page, "admin", "/platform", {});
  const f = (k: string) => page.locator(`[data-testid="agency-figure"][data-key="${k}"]`);
  await expect(f("stopped")).toHaveAttribute("href", "/content?status=failed&status=held");
  await expect(f("stopped")).toHaveAttribute("data-needs", "true");
  await expect(f("running")).toContainText("Fixture meaning of Work running now");
  await expect(f("published")).toContainText("not counted yet"); // a list that is still being built is no zero
  await fits(page, "platform-figures");
});

test("steps that contradict each other are said first and nothing recommends to go on", async ({ page }) => {
  const broken = { ...PIECE_LEVEL, state: "unknown", advice: { headline: "Do not rely on this", may_go_on: false, text: "" }, piece: { ...(PIECE_LEVEL.piece as unknown as object), broken: "a later step ended before an earlier one" } };
  await open(page, "admin", `/platform?client=fx-client-a&brand=fx-brand-a&piece=${CID}`, { "work/map": broken });
  await expect(page.getByTestId("map-broken")).toContainText("a later step ended before an earlier one");
  await expect(page.getByTestId("map-advice")).toHaveAttribute("data-go", "false");
  await expect(page.getByTestId("map-state").first()).toHaveAttribute("data-state", "unknown");
});

test("every page that follows by itself says when it is old, and nothing on it looks good then", async ({ page }) => {
  let down = false;
  await open(page, "editor", "/operations", {}, () => (down ? err(503, "SERVICE_UNAVAILABLE", "fixture outage") : undefined));
  await expect(page.getByTestId("holds")).toBeVisible();
  await expect(page.getByTestId("old-banner")).toHaveCount(0);
  down = true;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.getByTestId("old-banner")).toContainText("What you see is old");
  await expect(page.locator("html")).toHaveAttribute("data-old", "true");
  down = false;
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.getByTestId("old-banner")).toHaveCount(0);
  await expect(page.locator("html")).not.toHaveAttribute("data-old", "true");
});

// ---- stops --------------------------------------------------------------------------------------------------------------
test("one client is stopped with its name typed and a reason, every page says so, and it goes on again", async ({ page }) => {
  let on = false;
  const list = () => ({ ...w.noStops(true), active: on ? [w.stopOf()] : [] });
  const log = await open(page, "admin", "/platform", { "platform/clients": { items: [{ tenant_id: "fx-client-a", name: "fx-client-a", display_name: "Fixture Client A", status: "active", counts: {} }], total: 1, limit: 25, offset: 0 } }, (c) => {
    if (c.path === "work/stops" && c.method === "GET") return { body: list() };
    if (c.path === "work/stops/preview") return { body: { affected: { publications: 0, running: 1, schedules: 2, waiting: 3 }, brand_id: null, level: "tenant", tenant_id: "fx-client-a" } };
    if (c.path === "work/stops") return (on = true), { body: w.stopOf() };
    if (c.path.endsWith("/end")) return (on = false), { body: { handed_back: { decided: 0, productions: 1, runs: 1 }, pause_id: w.stopOf().pause_id, resumed_at: w.WT } };
    return undefined;
  });
  await expect(page.getByTestId("stops-none")).toBeVisible();
  await expect(page.getByTestId("stop-banner")).toHaveCount(0);
  await page.getByTestId("stop-open").click();
  await page.getByTestId("stop-client").selectOption("fx-client-a");
  await expect(page.getByTestId("stop-preview")).toContainText("3 waiting run(s)");
  await page.getByTestId("stop-dialog-reason").fill("Fixture reason of the stop");
  await expect(page.getByTestId("stop-dialog-submit")).toBeDisabled(); // the name is not typed yet
  await page.getByTestId("stop-confirm").fill("fx-client-a");
  await page.getByTestId("stop-dialog-submit").click();
  await expect(page.getByTestId("stop-row")).toContainText("Fixture reason of the stop");
  expect(posts(log.calls, "work/stops")[0].body).toMatchObject({ level: "tenant", tenant_id: "fx-client-a", confirm: "fx-client-a", reason: "Fixture reason of the stop" });
  await page.reload();
  await expect(page.getByTestId("stop-banner")).toContainText("Some work is stopped");
  await page.getByTestId("stop-end").click();
  await say(page, "stop-end-dialog", "The fixture trouble is over");
  await expect(page.getByTestId("stops-none")).toBeVisible();
  expect(posts(log.calls, `work/stops/${w.stopOf().pause_id}/end`)).toHaveLength(1);
});

test("a client reads that work is paused, not why, and gets no button", async ({ page }) => {
  await open(page, "viewer", "/content", { "work/stops": { ...w.noStops(), active: [w.stopOf({ reason: null, paused_by: null, client_message: "We check something. Nothing is lost.", may_end: false, affected: null })] } });
  await expect(page.getByTestId("stop-banner")).toContainText("We check something. Nothing is lost.");
  await expect(page.getByTestId("stop-banner").getByRole("link")).toHaveCount(0);
  await expect(page.getByTestId("stop-end")).toHaveCount(0);
});

// ---- one piece by hand --------------------------------------------------------------------------------------------------
test("a piece is taken over, its words become a new version, and it is handed back for another person's decision", async ({ page }) => {
  const mine = { active: true, mine: true, holder: "fx-editor", holder_name: "Fixture Editor", since: w.WT, reason: "The title is wrong", fence: 1, actions: { take: { allowed: false, reason: null }, edit: w.yes, evidence: w.yes, reassign: w.yes, hand_back: w.yes } };
  let now = w.piece();
  let stale = true;
  const at = `work/pieces/${CID}`;
  const log = await open(page, "editor", `/content/${CID}`, {}, (c) => {
    if (c.path === at) return { body: now };
    if (c.path === `${at}/take`) return { body: (now = w.piece(mine)) };
    if (c.path === `${at}/edit`) return stale ? ((stale = false), err(409, "FENCE_CONFLICT", "changed hands")) : { body: (now = w.piece({ ...mine, version: 2, edited: true })) };
    if (c.path === `${at}/hand-back`) return { body: (now = w.piece({ version: 2, edited: true, fence: 1 })) };
    return undefined;
  });
  await page.getByTestId("piece-take").click();
  await say(page, "piece-take-dialog", "The title is wrong");
  await expect(page.getByTestId("piece-holder")).toContainText("You have this piece");
  await page.getByTestId("piece-edit").click();
  await page.getByTestId("piece-title").fill("A budget in three rules");
  const save = page.getByTestId("piece-edit-dialog").getByRole("button", { name: "Save as a new version" });
  await save.click();
  await expect(page.getByTestId("piece-edit-error")).toContainText("changed since it was loaded"); // no success, the words stay
  await expect(page.getByTestId("piece-title")).toHaveValue("A budget in three rules");
  await save.click();
  await expect(page.getByTestId("piece-control")).toContainText("Saved as version 2");
  expect(posts(log.calls, `${at}/edit`)[1].body).toMatchObject({ fence: 1, expected_version: 1, title: "A budget in three rules", text: "Three rules for a budget.", call_to_action: "Read more" });
  await page.getByTestId("piece-back").click();
  await say(page, "piece-back-dialog", "The title is right now");
  await expect(page.getByTestId("piece-control")).toContainText("waits for the decision of another person");
  expect(posts(log.calls, `${at}/hand-back`)[0].body).toMatchObject({ fence: 1, outcome: "go_on", note: "The title is right now" });
});

test("while somebody else has the piece nobody is offered to change it", async ({ page }) => {
  const why = "Only the person who has the piece can do this.";
  const no = { allowed: false, reason: why };
  await open(page, "editor", `/content/${CID}`, { [`work/pieces/${CID}`]: w.piece({ active: true, holder: "fx-second", holder_name: "Fixture Second", since: w.WT, reason: "The picture is wrong", fence: 4, actions: { take: no, edit: no, evidence: no, reassign: no, hand_back: no } }) });
  await expect(page.getByTestId("piece-holder")).toContainText("Fixture Second has this piece");
  await expect(page.getByTestId("piece-take")).toHaveCount(0);
  await expect(page.getByTestId("piece-edit")).toBeDisabled();
  await expect(page.getByTestId("piece-edit-reason")).toContainText(why);
});

test("evidence goes to whoever decides, and an order without an outcome lets the piece only be stopped", async ({ page }) => {
  const at = `work/pieces/${CID}`;
  const mine = { active: true, mine: true, holder: "fx-editor", holder_name: "Fixture Editor", since: w.WT, reason: "The title is wrong", fence: 1, actions: { take: { allowed: false, reason: null }, edit: w.yes, evidence: w.yes, reassign: w.yes, hand_back: w.yes } };
  const text = "1 order to an outside service for this piece has no known outcome yet.";
  const added = { event: "evidence_added", actor: "fx-editor", actor_name: "Fixture Editor", to_actor: null, to_name: null, reason: null, detail: { source: "Yearly report, page 4", url: "https://fixture.test/report" }, fence: 1, at: w.WT };
  let now = w.piece(mine);
  const log = await open(page, "editor", `/content/${CID}`, {}, (c) => {
    if (c.path === at) return { body: now };
    if (c.path === `${at}/evidence`) return { body: (now = w.piece({ ...mine, events: [added], unclear: { count: 1, since: w.WT, providers: null, text } })) };
    if (c.path === `${at}/hand-back`) return { body: (now = w.piece()) };
    return undefined;
  });
  await page.getByTestId("piece-evidence").click();
  const dialog = page.getByTestId("piece-evidence-dialog");
  const add = dialog.getByRole("button", { name: "Add it" });
  await dialog.getByTestId("piece-evidence-source").fill("Yearly report, page 4");
  await dialog.getByTestId("piece-evidence-url").fill("http://fixture.test/report");
  await expect(add).toBeDisabled();
  await dialog.getByTestId("piece-evidence-url").fill("https://fixture.test/report");
  await add.click();
  await expect(page.getByTestId("piece-unclear")).toContainText(text);
  expect(posts(log.calls, `${at}/evidence`).map((c) => c.body)).toEqual([{ fence: 1, source: "Yearly report, page 4", url: "https://fixture.test/report", note: null }]);
  await page.getByTestId("piece-events").locator("summary").click();
  await expect(page.getByTestId("piece-events").getByRole("link", { name: "Open the source" })).toHaveAttribute("href", "https://fixture.test/report");
  await page.getByTestId("piece-back").click();
  const back = page.getByTestId("piece-back-dialog");
  await expect(back.getByTestId("piece-go-on")).toBeDisabled();
  await expect(back.getByTestId("piece-back-unclear")).toContainText(text);
  await back.getByTestId("piece-stop").check();
  await say(page, "piece-back-dialog", "It is out of date");
  await expect.poll(() => posts(log.calls, `${at}/hand-back`).map((c) => c.body)).toEqual([{ fence: 1, outcome: "stop", note: "It is out of date" }]);
});

// ---- a decision ---------------------------------------------------------------------------------------------------------
const CARD = "work/decisions/fx-approval-c1";
test("a decision page shows evidence, options and the exact version; against the recommendation it asks why", async ({ page }) => {
  let state = "open";
  const log = await open(page, "approver", "/approvals/fx-approval-c1", { "work/assignments": w.who("approval", "fx-approval-c1"), [`work/pieces/${CID}`]: w.piece() }, (c) => {
    if (c.path === CARD) return { body: w.decision(state === "open" ? { earlier: [{ approval_id: "fx-approval-c0", approved: true, at: w.WT, by: "Fixture Approver", counts: false, note: "The first words", same_piece: true, title: "Budgeting basics (fixture)" }] } : { state, decided_by: "Fixture Approver", options: [], recommendation: { because: [], headline: "Decided", option: null } }) };
    if (c.path === `work/pieces/${CID}`) return { body: w.piece({ actions: { take: { allowed: false, reason: "Only an editor of the brand may do this." }, edit: w.yes, evidence: w.yes, reassign: w.yes, hand_back: w.yes } }) };
    if (c.path === `content/items/${CID}/approve`) return (state = "approved"), { body: { approval_decision: "GO", approval_id: "fx-approval-c1", item: {} } };
    return undefined;
  });
  await expect(page.getByTestId("decision")).toHaveAttribute("data-state", "open");
  await expect(page.locator('[data-testid="decision-point"][data-key="claims"]')).toContainText("Not known");
  await expect(page.getByTestId("decision-uncertainty")).toContainText("not reported");
  await expect(page.getByTestId("decision-bound")).toContainText("Version of the piece");
  await expect(page.getByTestId("decide-approve_for_publication")).toBeDisabled();
  await expect(page.getByTestId("decision-option-approve_for_publication")).toContainText("It contains test material.");
  await expect(page.getByTestId("decision-past")).toContainText("no longer valid"); // an earlier approval never looks like one in force
  await expect(page.getByTestId("decision")).not.toContainText(CODES);
  await expect(page.getByTestId("piece-take")).toBeDisabled(); // who may only decide reads why, and changes nothing
  await expect(page.getByTestId("piece-take-reason")).toContainText("Only an editor");
  await fits(page, "decision");
  await page.getByTestId("decide-approve").click();
  const send = page.getByTestId("decision-dialog").getByRole("button", { name: "Approve" });
  await expect(send).toBeDisabled(); // the recommendation is to look first: a reason is needed
  await page.getByTestId("decision-note").fill("I read the claims myself");
  await send.click();
  await expect(page.getByTestId("decision")).toHaveAttribute("data-state", "approved");
  expect(posts(log.calls, `content/items/${CID}/approve`)[0].body).toMatchObject({ asset_hash: "a".repeat(64), content_version: 1, expected_version: 1, for_publication: false, note: "I read the claims myself" });
});

test("the list of decisions and the open question fit a desk and a phone, also without a mouse", async ({ page }) => {
  await open(page, "approver", "/approvals");
  await expect(page.getByTestId("approvals-tab-all")).toBeVisible();
  await fits(page, "approvals");
  await open(page, "approver", "/approvals/fx-approval-c1", { "work/assignments": w.who("approval", "fx-approval-c1"), [`work/pieces/${CID}`]: w.piece() }, (c) => (c.path === CARD ? { body: w.decision() } : undefined));
  for (const [width, height] of [[1440, 900], [390, 844]] as const) {
    await page.setViewportSize({ width, height });
    await page.getByTestId("decide-approve").focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByTestId("decision-dialog");
    await expect(dialog).toBeVisible();
    const box = (await dialog.boundingBox())!;
    expect(box.x, `at ${width}`).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width, `at ${width}`).toBeLessThanOrEqual(width);
    const send = dialog.getByRole("button", { name: "Approve" });
    await page.getByTestId("decision-note").fill("I read the claims myself");
    await send.scrollIntoViewIfNeeded();
    await expect(send).toBeInViewport({ ratio: 1 });
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId("decision")).toHaveAttribute("data-state", "open"); // closing decides nothing
  }
});

test("an approval for publication is about the checks shown here: each open point is confirmed first", async ({ page }) => {
  const passport = {
    approval: null, can_record: false, changed: [], components: [], content_id: CID, finished: true, history: [], is_recorded: false, offers: [], passport_sha256: "b".repeat(64), publications: [], recorded_version: null, why_not: null,
    checks: [{ key: "facts", label: "Facts", reasons: [], state: "pass" }, { key: "rights", label: "Rights", reasons: ["The music is licensed until March."], state: "open" }],
  };
  const options = [{ key: "approve_for_publication", label: "Approve for publication", effect: "A person may then plan a post.", undo: "A change makes it invalid.", allowed: true, reason: null }];
  const log = await open(page, "approver", "/approvals/fx-approval-c1", { "work/assignments": w.who("approval", "fx-approval-c1"), [`content/items/${CID}/passport`]: passport }, (c) => {
    if (c.path === CARD) return { body: w.decision({ options, recommendation: { because: [], headline: "Approve", option: "approve" } } as never) };
    if (c.path === `content/items/${CID}/approve`) return { body: { approval_decision: "GO", approval_id: "fx-approval-c1", item: {} } };
    return undefined;
  });
  await page.getByTestId("decide-approve_for_publication").click();
  const send = page.getByTestId("decision-dialog").getByTestId("confirm-submit");
  await expect(page.getByTestId("approval-checks")).toContainText("licensed until March");
  await expect(send).toBeDisabled();
  await page.getByTestId("approval-check-rights").check();
  await send.click();
  await expect.poll(() => posts(log.calls, `content/items/${CID}/approve`)[0]?.body).toMatchObject({ for_publication: true, passport_sha256: "b".repeat(64), confirmed_checks: ["rights"] });
});

test("a decision about an older version is refused and says so; a replaced request offers nothing", async ({ page }) => {
  let replaced = false;
  await open(page, "approver", "/approvals/fx-approval-c1", { "work/assignments": w.who("approval", "fx-approval-c1"), [`work/pieces/${CID}`]: w.piece() }, (c) => {
    if (c.path === CARD) return { body: w.decision(replaced ? { state: "superseded", state_reason: "Version 2 replaced it.", options: [], recommendation: { because: [], headline: "Nothing to decide here", option: null } } : {}) };
    if (c.path === `content/items/${CID}/reject`) return err(409, "CONTENT_VERSION_CONFLICT", "changed");
    return undefined;
  });
  await page.getByTestId("decide-reject").click();
  await page.getByTestId("decision-note").fill("The claims are wrong");
  await page.getByTestId("decision-dialog").getByRole("button", { name: "Reject" }).click();
  await expect(page.getByTestId("decision-refused")).toContainText("changed after you opened this page");
  await expect(page.getByTestId("decision")).toHaveAttribute("data-state", "open");
  replaced = true;
  await page.reload();
  await expect(page.getByTestId("decision-badge")).toHaveText("Replaced by a newer version");
  await expect(page.getByTestId("decision-options")).toHaveCount(0);
});

test("a draft without a page of its own shows all its words; who cannot hand out work reads that, not a stop sign", async ({ page }) => {
  const words = `${"Write the plan down first. ".repeat(60)}The last sentence.`;
  await open(page, "approver", "/approvals/fx-approval-c1", {}, (c) => {
    if (c.path === CARD) return { body: w.decision({ content_id: null, text: words, group: "draft", bound_to: { ...(w.decision() as { bound_to: object }).bound_to, piece_version: null, files: null } } as never) };
    if (c.path === "work/assignments") return err(403, "FORBIDDEN", "only people of the team hand out work");
    return undefined;
  });
  await expect(page.getByTestId("decision-text")).toHaveText(words);
  await expect(page.getByTestId("assign-not-you")).toBeVisible();
  await expect(page.getByTestId("access-denied")).toHaveCount(0);
  await expect(page.getByTestId("decision-bound")).not.toContainText("not reported");
  await fits(page, "decision-text");
});

test("a working step says what was found and what an approval does, without the numbers of our parts", async ({ page }) => {
  const sha = "ab".repeat(32);
  const words = `Metric report for W18 (A38 C045): 3 usable.\nPolicy hash ${sha}; parent none.\nApprove to keep it; reject to discard it.`;
  const said = /Metric report for the workflow: 3 usable\..*Approve to keep it; reject to discard it\./s;
  const base = baseFixtures().approvals as { items: Record<string, unknown>[] };
  const step = { ...base.items[0], approval_id: "fx-approval-c1", group: "working_step", display_title: "Metric report (SYNTHETIC_ONLY)", decision: "PENDING", why_not: null,
    about: { content_id: null, execution: { kind: "workflow", id: "fx-run" }, workflow: "Metrics", format_label: null, status_label: null, thumbnail_sha256: null, media_status: null, words } };
  await open(page, "approver", "/approvals/fx-approval-c1", { approvals: { ...base, items: [step], next_cursor: null, counts: null } }, (c) =>
    c.path === CARD ? { body: w.decision({ content_id: null, text: words, title: "Metric report (SYNTHETIC_ONLY)", group: "working_step", bound_to: { ...(w.decision() as { bound_to: object }).bound_to, piece_version: null, files: null } } as never) } : undefined);
  await expect(page.locator("h1")).toHaveText("Metric report (synthetic only)");
  await expect(page.getByTestId("decision-text")).toHaveText(said);
  await expect(page.getByTestId("decision-text")).not.toContainText(/abab|\b[ACW]\d{2,3}\b/);
  await expect(page.locator("main")).toContainText("The stored record keeps them.");
  await fits(page, "decision-text");
  await page.goto("/approvals");
  await page.getByTestId("approval-title").first().click();
  await expect(page.getByTestId("approval-detail").getByTestId("approval-draft")).toHaveText(said);
  await expect(page.getByTestId("approval-no-preview")).toHaveCount(0);
});

// ---- on hold ------------------------------------------------------------------------------------------------------------
test("what is on hold is given to a person with a time limit", async ({ page }) => {
  let has: unknown = null;
  const log = await open(page, "editor", "/operations", {}, (c) => {
    if (c.path === "work/holds") return { body: { complete: false, items: [w.hold({ assignment: has })], total: 1 } };
    if (c.path === "work/assignments" && c.method === "GET") return { body: w.who("hold", CID, has) };
    if (c.path === "work/assignments") return (has = w.given({ kind: "hold", ref: CID, assignee: "fx-second", assignee_name: "Fixture Second" })), { body: w.who("hold", CID, has) };
    return undefined;
  });
  const holds = page.getByTestId("holds");
  await expect(holds).toContainText("more may be on hold"); // an unfinished list is not "nothing"
  await expect(holds.getByTestId("hold-row")).toContainText("2 days");
  await holds.getByTestId("hold-assign").click();
  await holds.getByTestId("assign-open").click();
  await page.getByTestId("assign-who").selectOption("fx-second");
  await page.getByTestId("assign-dialog").getByRole("button", { name: "Give it" }).click();
  await expect(holds.getByTestId("hold-person")).toContainText("Fixture Second");
  expect(posts(log.calls, "work/assignments")[0].body).toMatchObject({ kind: "hold", ref: CID, assignee: "fx-second", due_at: null, replaces: null });
  await holds.getByTestId("holds-nobody").check();
  await expect(holds.getByTestId("holds-empty")).toContainText("Everything on hold has a person");
  await fits(page, "operations");
});

test("somebody of one property sees who has a piece of the whole brand and cannot hand it out", async ({ page }) => {
  const why = "This belongs to the whole brand; somebody with access to the whole brand changes it.";
  await open(page, "editor", "/operations", {}, (c) => {
    if (c.path === "work/holds") return { body: { complete: true, items: [w.hold()], total: 1 } };
    return c.path === "work/assignments" ? { body: { ...(w.who("hold", CID, null) as object), not_yours: why } } : undefined;
  });
  const holds = page.getByTestId("holds");
  await holds.getByTestId("hold-assign").click();
  await expect(holds.getByTestId("assign-not-yours")).toContainText("This belongs to the whole brand");
  await expect(holds.getByTestId("assign-open")).toHaveCount(0);
  await fits(page, "operations");
});

test("work about the same subject goes to one person, or to two with a reason", async ({ page }) => {
  const other = { assignment_id: "00000000-0000-4000-8000-000000000702", ref: "fx-content-message", subject: "Rollover costs over a long weekend", assignee: "fx-approver", assignee_name: "Fixture Approver", due_at: null };
  let doubles: unknown[] = [];
  const log = await open(page, "editor", "/operations", {}, (c) => {
    if (c.path === "work/holds") return { body: { complete: true, items: [w.hold()], total: 1 } };
    if (c.path !== "work/assignments") return undefined;
    if (c.method === "GET") return { body: w.who("hold", CID, null, undefined, doubles) };
    if (!(c.body as { same: string | null }).same) {
      doubles = [other]; // somebody got it since this page was loaded
      return err(409, "SAME_SUBJECT", "somebody else has work about the same subject");
    }
    return { body: w.who("hold", CID, w.given({ kind: "hold", ref: CID, assignee: "fx-second", assignee_name: "Fixture Second" })) };
  });
  const holds = page.getByTestId("holds");
  await holds.getByTestId("hold-assign").click();
  await holds.getByTestId("assign-open").click();
  await page.getByTestId("assign-who").selectOption("fx-second");
  const dialog = page.getByTestId("assign-dialog"), send = dialog.getByRole("button", { name: "Give it" });
  await send.click();
  await expect(dialog.getByTestId("assign-same")).toContainText("Fixture Approver: Rollover costs over a long weekend");
  await expect(send).toBeDisabled(); // a person decides who does it
  await page.getByTestId("assign-who").selectOption("fx-approver");
  await expect(dialog.getByTestId("assign-same")).toHaveCount(0); // the one who has the other piece anyway
  await page.getByTestId("assign-who").selectOption("fx-second");
  await dialog.getByTestId("assign-separate").check();
  await expect(send).toBeDisabled();
  await dialog.getByLabel("Why two people do it (at least 10 characters)").fill("the film explains it to beginners");
  await expect(send).toBeEnabled();
  await dialog.getByTestId("assign-together").check();
  await fits(page, "assign-same");
  await send.click();
  await expect(page.getByTestId("assign-dialog")).toHaveCount(0);
  const sent = posts(log.calls, "work/assignments");
  expect(sent.map((x) => x.body)).toMatchObject([{ same: null, others: [] }, { assignee: "fx-second", same: "together", others: [other.assignment_id] }]);
});

test("a long list of holds starts short", async ({ page }) => {
  const items = Array.from({ length: 40 }, (_, i) => w.hold({ content_id: `fx-content-h${i}` }));
  await open(page, "editor", "/operations", { "work/holds": { complete: true, items, total: 40 } });
  await expect(page.getByTestId("hold-row")).toHaveCount(12);
  await page.getByTestId("holds-more").click();
  await expect(page.getByTestId("hold-row")).toHaveCount(37);
  await page.getByTestId("holds-more").click();
  await expect(page.getByTestId("hold-row")).toHaveCount(40);
  await expect(page.getByTestId("holds-more")).toHaveCount(0);
});

test("what was given to me stands on my first page and says when it is late", async ({ page }) => {
  await open(page, "editor", "/operations", { "work/assignments/mine": { items: [w.given({ assignee: "fx-editor", due_at: "2026-12-01T10:00:00.000Z" })] } });
  await expect(page.getByTestId("mine-row")).toContainText("Late since");
  await expect(page.getByTestId("mine-row").getByRole("link")).toHaveAttribute("href", "/approvals/fx-approval-c1");
});

test("a launch given to me leads to the page where the launch is finished", async ({ page }) => {
  await open(page, "editor", "/operations", { "work/assignments/mine": { items: [w.given({ kind: "task", ref: "launch:fx-p1", brand_id: "fx-brand-a", assignee: "fx-editor" })] } });
  const link = page.getByTestId("mine-row").getByRole("link");
  await expect(link).toHaveText("The launch of a property");
  await expect(link).toHaveAttribute("href", "/onboarding?brand=fx-brand-a");
});

// ---- incidents ----------------------------------------------------------------------------------------------------------
test("an incident: stopped, repaired, checked by a second person, closed, and only then let go on", async ({ page }) => {
  let now = w.incident();
  let events = [{ actor: "fx-second", at: w.WT, detail: {}, event: "opened" }];
  const at = `guardian/incidents/${now.incident_id}`;
  const log = await open(page, "admin", `/platform/guardian/incidents/${now.incident_id}?client=fx-client-a`, { "work/assignments": w.who("incident", now.incident_id) }, (c) => {
    if (c.path === at) return { body: { ...now, events } };
    if (!c.path.startsWith(`${at}/`)) return undefined;
    const step = c.path.slice(at.length + 1);
    const done = { freeze: "work_stopped", release: "work_released", repair: "repaired", close: "closed" }[step] ?? step;
    now = { ...now, ...{ freeze: { work_stopped: true }, release: { work_stopped: false }, repair: { state: "repaired", repair: "The key of the provider was renewed", repair_proof: "Three images arrived", cause: "provider", repaired_by: "fx-third", repaired_at: w.WT }, close: { state: "closed", close_note: "Checked", closed_by: "fx-admin", closed_at: w.WT } }[step] } as typeof now;
    events = [...events, { actor: "fx-admin", at: w.WT, detail: {}, event: done }];
    return { body: now };
  });
  await page.getByTestId("incident-freeze").click();
  await say(page, "incident-dialog", "Every order fails");
  await expect(page.getByTestId("incident-work")).toHaveText("Work is stopped");
  await page.getByTestId("incident-repair").click();
  const report = page.getByTestId("incident-repair-dialog").getByRole("button", { name: "Report it" });
  await page.getByTestId("incident-repair-text").fill("The key of the provider was renewed");
  await page.getByTestId("incident-repair-proof").fill("Three images arrived");
  await expect(report).toBeDisabled(); // no cause chosen yet
  await page.getByTestId("incident-repair-cause").selectOption("provider");
  await report.click();
  await expect(page.getByTestId("incident-badge")).toHaveText("Repaired, not checked"); // repaired is not solved
  await page.getByTestId("incident-close").click();
  await say(page, "incident-dialog", "I saw three images");
  await expect(page.getByTestId("incident-badge")).toHaveText("Checked and closed");
  await expect(page.getByTestId("incident-part-5")).toContainText("Closing starts nothing"); // closed starts nothing
  await fits(page, "incident");
  await page.getByTestId("incident-release").click();
  await say(page, "incident-dialog", "The provider works again");
  await expect(page.getByTestId("incident-part-5")).toHaveAttribute("data-done", "true");
  expect(posts(log.calls, `${at}/repair`)[0].body).toMatchObject({ tenant_id: "fx-client-a", cause: "provider", repair: "The key of the provider was renewed", proof: "Three images arrived" });
});

test("whoever repaired it cannot check it", async ({ page }) => {
  const i = w.incident({ state: "repaired", repair: "The key was renewed", repair_proof: "Images arrived", cause: "provider", repaired_by: "fx-admin", repaired_at: w.WT });
  await open(page, "admin", `/platform/guardian/incidents/${i.incident_id}?client=fx-client-a`, { [`guardian/incidents/${i.incident_id}`]: { ...i, events: [] }, "work/assignments": w.who("incident", i.incident_id) });
  await expect(page.getByTestId("incident-close")).toBeDisabled();
  await expect(page.getByTestId("incident-refuse")).toBeDisabled();
  await expect(page.getByTestId("incident-second")).toContainText("Another person");
});

test("the list of incidents and what happened over all clients, and opening one", async ({ page }) => {
  const log = await open(page, "admin", "/platform/guardian/incidents", {
    "guardian/incidents": { items: [w.incident({ work_stopped: true })] },
    "work/timeline": { days: 7, more: false, read_at: w.WT, items: [w.happened("incident", "opened", { title: "Fixture images fail" }), w.happened("alert", "opened", { severity: "critical", by_program: true, title: "Fixture disk is full" }), w.happened("stop", "stopped", { title: "tenant" })] },
  }, (c) => (c.path === "guardian/incidents" && c.method === "POST" ? { body: w.incident({ title: "A new fixture incident" }) } : undefined));
  await expect(page.getByTestId("incident-row")).toContainText("Work is stopped");
  await expect(page.getByTestId("incident-row")).toContainText("Client Fixture Client A");
  await expect(page.getByTestId("timeline-entry")).toHaveCount(3);
  await page.getByTestId("timeline-part-alert").click();
  await expect(page.getByTestId("timeline-entry")).toHaveCount(1);
  await expect(page.getByTestId("timeline-entry")).toContainText("by the system");
  await page.getByTestId("timeline-part-all").click();
  await expect(page.getByTestId("timeline")).not.toContainText(CODES);
  await fits(page, "incidents");
  await page.getByTestId("incident-open").click();
  const send = page.getByTestId("incident-open-dialog").getByRole("button", { name: "Open it" });
  await page.getByTestId("incident-title").fill("A new fixture incident");
  await expect(send).toBeDisabled();
  await page.getByTestId("incident-what").fill("Seen on the fixture page");
  await send.click();
  await expect(page.getByTestId("incident-done")).toContainText("No work is stopped by it yet");
  expect(posts(log.calls, "guardian/incidents")[0].body).toMatchObject({ title: "A new fixture incident", scope_level: "global", tenant_id: null, alert_id: null });
});

// ---- pieces at the same time --------------------------------------------------------------------------------------------
test("the number of pieces at the same time comes from measured work and waits for a second person", async ({ page }) => {
  const check = { execution_id: "fx-exec-places", target_role_id: "fx", status: "COMPLETED", spec_workflow_id: null, approval_id: "fx-approval-p1", approval_decision: "PENDING", action: "scale_down", activated: false, measured_here: true, current_workers: 3, recommended_workers: 2, created_at: w.WT, holds: [] };
  let asked = false;
  const log = await open(page, "editor", "/factory", { "factory/places": w.places({ windows: w.busyWindows, waiting: 4, per_place_hour: 1 }) }, (c) => {
    if (c.path === "factory/proposals") return { body: { items: asked ? [check] : [] } };
    if (c.path === "factory/measured") return (asked = true), { body: check };
    return undefined;
  });
  await expect(page.getByTestId("places-in-force")).toHaveText("3");
  await expect(page.getByTestId("places-windows")).toBeVisible();
  await expect(page.getByTestId("places")).not.toContainText(CODES);
  await fits(page, "places");
  await page.getByTestId("places-review").click();
  await page.getByTestId("places-wait").fill("0");
  const send = page.getByTestId("places-review-dialog").getByRole("button", { name: "Check it" });
  await expect(send).toBeDisabled();
  await page.getByTestId("places-wait").fill("30");
  await send.click();
  await expect(page.getByTestId("places-check")).toContainText("Waits for a decision");
  await expect(page.getByTestId("places-in-force")).toHaveText("3"); // asked is not approved
  await expect(page.getByTestId("places-check").getByRole("link")).toHaveAttribute("href", "/approvals/fx-approval-p1");
  expect(posts(log.calls, "factory/measured")[0].body).toMatchObject({ brand_id: "fx-brand-1", hours: 24, longest_wait_minutes: 30, provider_pieces_per_hour: null });
});

test("the administrator of the platform reads where the number of a client is set", async ({ page }) => {
  await open(page, "admin", "/factory", { brands: { items: [] } });
  await expect(page.getByTestId("places-no-brand")).toContainText("Each client sets this for its own brands");
  await expect(page.getByTestId("places-no-brand").getByRole("link")).toHaveAttribute("href", "/operations");
});

test("no measured work says not known, and who only approves is not offered a check", async ({ page }) => {
  await open(page, "approver", "/factory", { "factory/proposals": { items: [] }, "portal/me": { ...portalMe("approver"), roles: ["sandbox_approver"] } });
  await expect(page.getByText("A person with the role publisher or brand editor asks for a check.")).toBeVisible();
  await expect(page.getByTestId("places-none")).toBeVisible();
  await expect(page.getByTestId("places-state").or(page.getByTestId("places"))).toContainText("not known: nothing was finished in this time");
  await expect(page.getByTestId("places-review")).toHaveCount(0);
  await expect(page.getByTestId("places-end")).toHaveCount(0);
});

