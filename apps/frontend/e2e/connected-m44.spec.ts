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
  groups: [{ key: "real_content", title: "Real content" }, { key: "placements", title: "Open places" }], open: 1, decided: 0, effect: "NONE",
  items: [item("DEV", "real_content", { recordable: false }), item("PLACE", "placements", { refs: ["A00/C000/W00", "A00/C001/W00"], decision: DECIDED })],
};
const clients = { items: [{ tenant_id: "fx-a", status: "active" }], total: 1, limit: 50, offset: 0 };
const install = (page: Page, ctx: Parameters<typeof m37Gets>[0], extra: Record<string, unknown>, h?: (c: Call) => Reply) => installM37(page, { ...m37Gets(ctx), ...extra }, h);

test("owner decisions: a named person records one with a note; the open development test shows no invented money", async ({ page }) => {
  const log = await install(page, CTX_ADMIN, { "platform/decisions": LIST, "platform/clients": clients }, (c) => (c.method === "POST" && c.path === "platform/decisions/PLACE" ? { status: 201, body: LIST.items[1] } : undefined));
  await page.goto("/platform/decisions");
  await expect(page.getByTestId("decisions-count")).toHaveText("1 open · 0 decided");
  const dev = page.locator('[data-item="DEV"]');
  await expect(dev.getByTestId("test-mode")).toHaveAttribute("data-state", "absent");
  await expect(dev.getByTestId("test-mode")).toContainText("not reported");
  await expect(dev.getByRole("button")).toHaveCount(0);
  const it = page.locator('[data-item="PLACE"]');
  await expect(it).toHaveAttribute("data-open", "true"); // "later" keeps it open
  await expect(it).toContainText("A00/C000/W00 · A00/C001/W00");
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
  await install(page, CTX_ADMIN, { "platform/decisions": LIST, "platform/clients": clients, "platform/provider-selections/test-mode": mode });
  await page.goto("/platform/decisions");
  await expect(page.getByTestId("test-mode")).toHaveAttribute("data-state", "stopped");
  await expect(page.getByTestId("test-mode")).toContainText("a charge is unclear");
  await expect(page.getByTestId("test-mode-provider")).toContainText(/USD 15\.00.*USD 2\.50.*USD 0\.50.*USD 12\.00.*The limit is reached\./);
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
