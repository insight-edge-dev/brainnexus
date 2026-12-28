/**
 * Mission 44 (beyond RC4; sandbox, pre-T00) against the hermetic fixture backend: owner decisions, the client's content
 * settings and the approval queue. What the backend decides is proved by test_m44_owner_decisions, test_m43_provider_selection
 * and test_approval_separation.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_ADMIN, CTX_VIEWER, installM37, m37Gets, posts, type Call, type Reply } from "./fixtures/m37-backend";

const HASH = "a".repeat(64);
const item = (item_id: string, group: string, over: Record<string, unknown> = {}) => ({
  item_id, group, title: `Title of ${item_id}`, question: "What do you want?", recommendation: "Take the first way.", effect: "A step can run.", where: "Every brand", link: null,
  refs: [], recordable: true, item_sha256: HASH, decision: null, earlier: [], ...over,
});
const DECIDED = { decision_id: "11111111-1111-4111-8111-111111111111", outcome: "later", note: "after the holidays", person_name: "Test Person", decided_by: "fx-admin", decided_at: "2026-12-25T09:00:00.000Z", replaces: null, same_wording: false };
const LIST = {
  groups: [{ key: "real_content", title: "Real content" }, { key: "placements", title: "Open places" }], open: 2, decided: 0, effect: "NONE",
  items: [item("DEV", "real_content", { recordable: false }), item("PLACE", "placements", { refs: ["A00/C000/W00", "A00/C001/W00"], decision: DECIDED })],
};
const taken = (item_id: string, set: string, over: Record<string, unknown> = {}) => ({ item_id, set, role: "owner", state: "open", owner_name: null, named_at: null, decided_at: null, recordable: true, item_sha256: HASH, decision: null, earlier: [], ...over });
const TAKEN = { items: [taken("FX-1", "inherited"), taken("FX-2", "founder", { state: "fixed", recordable: false })], total: 2, open: 1, not_named: 1 };
const clients = { items: [{ tenant_id: "fx-a", status: "active" }], total: 1, limit: 50, offset: 0 };
const install = (page: Page, ctx: Parameters<typeof m37Gets>[0], extra: Record<string, unknown>, h?: (c: Call) => Reply) => installM37(page, { ...m37Gets(ctx), ...extra }, h);

test("owner decisions: a named person records one with a note; the open development test shows no invented money", async ({ page }) => {
  const log = await install(page, CTX_ADMIN, { "platform/decisions": LIST, "platform/decisions/inherited": TAKEN, "platform/clients": clients }, (c) => (c.method === "POST" && c.path === "platform/decisions/PLACE" ? { status: 201, body: LIST.items[1] } : undefined));
  await page.goto("/platform/decisions");
  await expect(page.getByTestId("decisions-count")).toHaveText("2 open · 0 decided");
  await expect(page.getByTestId("decisions-open").getByTestId("decision-item")).toHaveCount(2); // the number above is the number of the list
  await expect(page.locator('[data-item="DEV"]')).toContainText("open, in the terminal only");
  const dev = page.locator('[data-item="DEV"]');
  await expect(page.getByTestId("decision-item").first()).toHaveAttribute("data-item", "PLACE"); // what is typed in a terminal comes last
  await expect(page.getByTestId("test-mode")).toHaveCount(0);
  await dev.locator("summary").click();
  await expect(dev.getByTestId("test-mode")).toHaveAttribute("data-state", "absent");
  await expect(dev.getByTestId("test-mode")).toContainText("not reported");
  await expect(dev.getByRole("button")).toHaveCount(0);
  const it = page.locator('[data-item="PLACE"]');
  await expect(it).toHaveAttribute("data-open", "true"); // "later" keeps it open
  await expect(it).not.toContainText("A00/C000"); // the numbers of agents and abilities say nothing to a person
  await expect(it).toContainText("The text of this question changed after the decision");
  await it.getByTestId("decision-open").click();
  await page.getByTestId("decision-other").check();
  await page.getByTestId("decision-dialog-reason").fill("We take the second way.");
  await expect(page.getByTestId("decision-dialog-submit")).toBeDisabled(); // no name yet
  await page.getByTestId("decision-name").fill("Test Person");
  await page.getByTestId("decision-dialog-submit").click();
  await expect(page.getByTestId("decision-done")).toContainText("Nothing else was changed");
  expect(posts(log.calls, "platform/decisions/PLACE").map((c) => c.body)).toEqual([{ outcome: "other", note: "We take the second way.", person_name: "Test Person", item_sha256: HASH, replaces: DECIDED.decision_id }]);
});

test("owner decisions: the money of the development test and why it stopped", async ({ page }) => {
  const usd = 1_000_000;
  const mode = {
    mode: "development", ready: false, available_here: true, closed_because: null,
    providers: [{ provider_id: "openai", ready: false, reasons: [{ code: "X", message: "The limit is reached." }], limit_microcredits: 15 * usd, spent_microcredits: 2.5 * usd, reserved_microcredits: 0.5 * usd, remaining_microcredits: 12 * usd }],
    total_limit_microcredits: 45 * usd, total_spent_microcredits: 2.5 * usd, total_reserved_microcredits: 0.5 * usd, total_remaining_microcredits: 42 * usd,
    stopped: { code: "X", reason: "a charge is unclear", provider_id: "openai", detail: "", stopped_at: "2026-12-25T09:00:00.000Z" },
  };
  await install(page, CTX_ADMIN, { "platform/decisions": LIST, "platform/decisions/inherited": TAKEN, "platform/clients": clients, "platform/provider-selections/test-mode": mode });
  await page.goto("/platform/decisions");
  await page.locator('[data-item="DEV"] summary').click();
  await expect(page.getByTestId("test-mode")).toHaveAttribute("data-state", "stopped");
  await expect(page.getByTestId("test-mode")).toContainText("a charge is unclear");
  await expect(page.getByTestId("test-mode-provider")).toContainText(/USD 15\.00.*USD 2\.50.*USD 0\.50.*USD 12\.00.*The limit is reached\./);
});

test("owner decisions: open ones first, ten at a time; decided ones stay folded, the newest first", async ({ page }) => {
  const said = (day: string, outcome = "recommendation") => ({ ...DECIDED, outcome, decided_at: `2026-12-${day}T09:00:00.000Z` });
  const items = [item("OLD", "real_content", { decision: said("20") }), item("LATER", "real_content", { decision: said("21", "later") }), item("NEW", "placements", { decision: said("24") }),
    ...Array.from({ length: 12 }, (_, n) => item(`Q${n}`, "placements"))];
  await install(page, CTX_ADMIN, { "platform/decisions": { ...LIST, items, open: 13, decided: 2 }, "platform/clients": clients });
  await page.goto("/platform/decisions");
  const open = page.getByTestId("decisions-open"), decided = page.getByTestId("decisions-decided");
  await expect(open.getByTestId("decision-item")).toHaveCount(10);
  await expect(open.getByTestId("decision-item").first()).toContainText("Take the first way."); // the first one is unfolded
  await expect(open.getByTestId("decision-item").nth(1)).not.toContainText("Take the first way.");
  await expect(decided.getByTestId("decision-item")).toHaveCount(0);
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    if (process.env.BN_SHOTS) await page.screenshot({ path: `${process.env.BN_SHOTS}/decisions-${width}.png`, fullPage: true });
  }
  await open.getByTestId("decisions-open-more").click();
  await expect(open.getByTestId("decision-item")).toHaveCount(13);
  await expect(open.getByTestId("decision-item").last()).toHaveAttribute("data-item", "LATER");
  await expect(open.getByTestId("decisions-open-more")).toHaveCount(0);
  await expect(decided.getByTestId("decisions-decided-more")).toHaveText("Show 2 of 2");
  await decided.getByTestId("decisions-decided-more").click();
  expect(await decided.getByTestId("decision-item").evaluateAll((l) => l.map((x) => x.getAttribute("data-item")))).toEqual(["NEW", "OLD"]);
});

test("decisions taken over: the list says who is not named, and naming a person keeps the decision open", async ({ page }) => {
  const named = taken("FX-1", "inherited", { owner_name: "Test Person", named_at: "2026-12-27T09:00:00.000Z" });
  let done = false;
  const log = await install(page, CTX_ADMIN, { "platform/decisions": LIST, "platform/clients": clients }, (c) => {
    if (c.path === "platform/decisions/inherited/FX-1") return (done = true), { status: 201, body: named };
    if (c.path === "platform/decisions/inherited") return { body: done ? { ...TAKEN, items: [named, TAKEN.items[1]], not_named: 0 } : TAKEN };
    return undefined;
  });
  await page.goto("/platform/decisions");
  const at = (k: string) => page.getByTestId("decisions-inherited").locator(`[data-item="${k}"]`);
  await expect(page.getByTestId("inherited-count")).toHaveText("2 decisions · 1 open · 1 of them without a named person");
  await expect(at("FX-1")).toContainText("not named");
  await expect(at("FX-2")).toContainText("Settled in the specification");
  await expect(at("FX-2").getByRole("button")).toHaveCount(0);
  await at("FX-1").getByTestId("inherited-open").click();
  await page.getByTestId("inherited-dialog-reason").fill("Answers for the servers.");
  await expect(page.getByTestId("inherited-dialog-submit")).toBeDisabled(); // no name yet
  await page.getByTestId("inherited-name").fill("Test Person");
  await page.getByTestId("inherited-dialog-submit").click();
  await expect(at("FX-1")).toContainText("Test Person");
  await expect(at("FX-1")).toHaveAttribute("data-state", "open");
  await expect(page.getByTestId("inherited-count")).toContainText("0 of them without");
  expect(posts(log.calls, "platform/decisions/inherited/FX-1").map((c) => c.body)).toEqual([{ outcome: "later", note: "Answers for the servers.", person_name: "Test Person", item_sha256: HASH, replaces: null }]);
});

test("content settings: a client sees only its open options and a viewer cannot change them", async ({ page }) => {
  const person = { avatar_id: "look_a", name: "Look A", tags: ["business"], gender: null, orientation: "portrait", engines: ["avatar_6"], preview_image_url: null, preview_video_url: null, consent: { status: "NOT_RECORDED", expires_on: null }, client_may_choose: true, in_use: false };
  await install(page, CTX_VIEWER, {
    "provider-options": { tenant_id: "fx-a", brand_id: "fx-a-one", problem: null, version: 0, updated_by: null, updated_at: null, settings: [{ key: "avatar", options: ["look_a"], chosen: null, in_use: null }, { key: "narration", options: ["openai"], chosen: null, in_use: "openai" }] },
    "provider-options/presenters": { tenant_id: "fx-a", brand_id: "fx-a-one", accounts_read_at: null, presenters: [person], total_presenters: 1, voices: [], recommended: [], notes: [] },
  });
  await page.goto("/settings/content");
  await expect(page.getByTestId("content-settings")).toContainText("Look A");
  await expect(page.getByTestId("content-settings")).toContainText("Not cleared for use yet");
  await expect(page.getByTestId("content-settings").getByLabel("Narration voice").locator("option")).toHaveCount(2); // the platform's choice, and the one that is open
  await expect(page.getByTestId("settings-save")).toBeDisabled();
});
