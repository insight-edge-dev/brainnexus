/**
 * Mission 45 (PROPOSED), ADD-03: the overview of everything known about one brand, and all feedback of people with where it led.
 * Hermetic fixture backend: synthetic, never backend evidence (that is test_m45_training_center.py).
 */
import { expect, test } from "@playwright/test";
import type { AllFeedback, TrainingCenter } from "../src/contracts/generated";
import { KNOWLEDGE, client, installM37, summary } from "./fixtures/m37-backend";
import { m41Gets } from "./fixtures/m41-backend";

type Portal = Parameters<typeof m41Gets>[0];
const AT = "2026-12-20T08:00:00.000Z";
const RUN = "11111111-1111-4111-8111-111111111111";
const center = (o: Partial<TrainingCenter> = {}): TrainingCenter => ({
  tenant_id: "fx-client-a", brand_id: "fx-brand-a", team: true,
  documents: { in_use: 4, expired: 1, not_yet_valid: 0, archived: 2, not_ready: 0, to_approve: 3, failed: 1, ai_undecided: 2, changed_at: AT },
  work: { running: 0, last_finished_at: AT },
  sources: { active: 2, paused: 0, failing: 1, last_read_at: null },
  client_knowledge_allowed: true,
  known: { category: 7, client: 4, brand: 2, market: 0, rules: 1, voice: true, learning: 1, results: 0, plans: 3 },
  last_pieces: [{ execution_id: RUN, title: "Spring bread", used_at: AT, given: 3, named: 1 }],
  questions_30_days: { n: 5, last_at: AT },
  references: { approved: 1, waiting: 2 },
  memory_waiting: 1,
  instruction_drafts: 0,
  learning: { waiting: 2, applied: 1 },
  feedback: { total: 3, open: 1, more: false },
  ...o,
});
const row = (o: Partial<AllFeedback["items"][number]>): AllFeedback["items"][number] => ({
  id: "f1", about: "piece", kind: "revision", kind_text: "Changes asked for", said: "Shorter sentences, please.", at: AT, practice: false, yours: true, subject: "Spring bread", version: null, ref: `pr-${RUN}`,
  led_to: { state: "applied", text: "The next pieces follow it.", to: "proposal", ref: "p1" }, ...o,
});
const all = (o: Partial<AllFeedback> = {}): AllFeedback => ({
  tenant_id: "fx-client-a", brand_id: "fx-brand-a", team: true, matching: 2, total: 2, open: 1, more: false, counts: { piece: 1, knowledge: 1 },
  items: [row({}), row({ id: "f2", about: "knowledge", kind_text: "Review of an entry", said: "The price is old.", yours: false, subject: "Price list", version: 2, ref: "e1", led_to: { state: "open", text: "The entry is still in use.", to: "entry", ref: "e1" } })],
  ...o,
});
const gets = (who: Portal, c = center(), f = all()) => ({
  ...m41Gets(who), "training-center": c, "training-center/feedback": f,
  brands: { items: [{ tenant_id: "fx-client-a", brand_id: "fx-brand-a", name: "Fixture Brand", voice_summary: null, memory_item_count: 0, synthetic: true }], next_cursor: null, synthetic: true },
});

test("the overview says what is there, leads to each page, and names what nobody recorded", async ({ page }) => {
  await installM37(page, gets("editor"));
  await page.goto("/intelligence/center?brand=fx-brand-a");
  const at = page.getByTestId("center");
  await expect(at).toBeVisible();
  for (const [id, href, value] of [["in-use", "/intelligence/library", "4"], ["to-approve", "/intelligence/library", "3"], ["failed", "/intelligence/feed", "1"], ["sources", "/intelligence/sources", "2"], ["feedback", "/intelligence/feedback", "1"], ["learning", "/learning", "2"]] as const) {
    await expect(page.getByTestId(`center-${id}`)).toHaveAttribute("href", href);
    await expect(page.getByTestId(`center-${id}`)).toContainText(value);
  }
  await expect(page.getByTestId("center-pieces").getByRole("link", { name: "Spring bread" })).toHaveAttribute("href", `/intelligence/why?execution_id=${RUN}`);
  await expect(page.getByTestId("center-known")).toContainText("2 waiting for a decision");
  await expect(page.getByTestId("center-ai-use")).toContainText("2");
  await expect(page.getByTestId("center-ai-use")).toHaveAttribute("href", "/intelligence/sources#ai-use-h");
  for (const width of [390, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  }
});

for (const [who, first, then] of [
  ["editor", ["Universe", "Knowledge"], ["Universe", "Memory & Learning"]],
  ["admin", ["Intelligence"], ["Intelligence"]],
] as const) {
  test(`the ${who} finds the Training Center and the feedback from the start page by the menu`, async ({ page }) => {
    await installM37(page, gets(who));
    for (const [way, tab, path] of [[first, "Training Center", "/intelligence/center"], [then, "Feedback", "/intelligence/feedback"]] as const) {
      await page.goto("/");
      const menu = page.getByRole("navigation", { name: "Primary" });
      for (const entry of way) await menu.getByRole("link", { name: entry, exact: true }).first().click();
      const link = page.getByTestId("page-tabs").getByRole("link", { name: tab, exact: true });
      await link.click();
      await expect(page).toHaveURL(new RegExp(`${path}(\\?|$)`));
      await expect(link).toHaveAttribute("aria-current", "page");
    }
  });
}

test("a source that was never read has no invented time", async ({ page }) => {
  await installM37(page, gets("editor", center({ sources: { active: 1, paused: 0, failing: 0, last_read_at: null }, last_pieces: [] })));
  await page.goto("/intelligence/center?brand=fx-brand-a");
  await expect(page.getByTestId("center-sources")).toContainText("last read: not reported");
  await expect(page.getByTestId("center-no-pieces")).toBeVisible();
});

test("the Super Admin chooses the client first; the request names it", async ({ page }) => {
  const log = await installM37(page, {
    ...gets("admin"),
    "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a", display_name: "Fixture Client A" }], total: 1, limit: 100, offset: 0 },
    "clients/platform-operator": { ...client(), tenant_id: "platform-operator", name: "platform-operator", display_name: "Fixture Operator", brands: [] },
  });
  for (const path of ["/intelligence/center", "/intelligence/feedback"]) {
    await page.goto(path);
    await expect(page.getByText("Choose a client above").first()).toBeVisible();
  }
  expect(log.calls.filter((c) => c.path.startsWith("training-center"))).toEqual([]);
  await page.goto("/intelligence/center?tenant=fx-client-a&brand=fx-brand-a");
  await expect(page.getByTestId("center")).toBeVisible();
  const q = new URLSearchParams(log.calls.filter((c) => c.path === "training-center").at(-1)?.search);
  expect([q.get("tenant_id"), q.get("brand_id")]).toEqual(["fx-client-a", "fx-brand-a"]);
});

test("each word of a person says where it led, with the way there; the filter is asked of the server", async ({ page }) => {
  const log = await installM37(page, gets("editor"));
  await page.goto("/intelligence/feedback?brand=fx-brand-a");
  const rows = page.getByTestId("feedback-row");
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("Used");
  await expect(rows.first().getByRole("link", { name: "Learning" })).toHaveAttribute("href", "/learning");
  await expect(rows.last()).toContainText("Needs a decision");
  await expect(rows.last().getByRole("link", { name: "Library" })).toHaveAttribute("href", "/intelligence/library");
  await page.getByTestId("feedback-led").selectOption("open");
  await expect.poll(() => log.calls.some((c) => c.path === "training-center/feedback" && new URLSearchParams(c.search).get("state") === "open")).toBe(true);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
});

test("answers for a read-only account: no figure of the team, no link to a page of the team", async ({ page }) => {
  await installM37(page, gets("editor", center({ team: false, known: null, learning: null, instruction_drafts: null, memory_waiting: null }), all({ team: false, items: [row({})], total: 1, matching: 1, counts: { piece: 1 } })));
  await page.goto("/intelligence/center?brand=fx-brand-a");
  await expect(page.getByTestId("center")).toBeVisible();
  await expect(page.getByTestId("center-learning")).toHaveCount(0);
  await expect(page.getByTestId("center-known")).toHaveCount(0);
  await page.goto("/intelligence/feedback?brand=fx-brand-a");
  await expect(page.getByTestId("feedback-row")).toHaveCount(1);
  await expect(page.getByTestId("feedback-row").getByRole("link")).toHaveCount(0);
});

test("a client's editor decides about a waiting text of the brand and is led to it; no way leads to a page that is closed for them", async ({ page }) => {
  const known = { ...KNOWLEDGE, brand_id: "fx-brand-a" };
  const log = await installM37(
    page,
    { ...gets("editor", center({ instruction_drafts: 2 }), all({ items: [row({ id: "f3", about: "instruction", led_to: { state: "open", text: "A better instruction was written.", to: "instruction", ref: "d1" } })], total: 1, matching: 1, counts: { instruction: 1 } })), knowledge: known },
    (c) => (c.method === "POST" && c.path.startsWith("knowledge/chunks/") ? { body: { chunk_id: KNOWLEDGE.chunks[0].chunk_id, review_id: RUN, decision: "APPROVED" } } : undefined),
  );
  await page.goto("/intelligence/center?brand=fx-brand-a");
  await expect(page.getByTestId("center-known")).toContainText("2 open, kept by the platform's team");
  await expect(page.locator('main a[href^="/prompts"]')).toHaveCount(0);
  await page.getByTestId("center-memory-waiting").click();
  await expect(page.getByTestId("ws-tab-knowledge")).toHaveText("Brand knowledge");
  await expect(page.getByTestId("ws-tab-knowledge")).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("kb-role-note")).toHaveCount(0);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  }
  await page.getByTestId("kb-approve").first().click();
  await page.getByTestId("kb-review-dialog").getByRole("textbox").fill("Checked against the brand guide.");
  await page.getByTestId("kb-review-dialog").getByRole("button", { name: "Approve" }).click();
  await expect.poll(() => log.calls.find((c) => c.method === "POST" && c.path === `knowledge/chunks/${KNOWLEDGE.chunks[0].chunk_id}/review`)?.body).toMatchObject({ brand_id: "fx-brand-a", decision: "APPROVED" });
  await page.goto("/workspace"); // the section stands on the page without an address by hand
  await page.getByTestId("ws-tab-knowledge").click();
  await expect(page.getByTestId("ws-knowledge")).toBeVisible();
  await page.goto("/intelligence/feedback?brand=fx-brand-a");
  await expect(page.getByTestId("feedback-row")).toContainText("A better instruction was written.");
  await expect(page.getByTestId("feedback-row").getByRole("link")).toHaveCount(0);
});

test("a read-only account is not offered the section of brand knowledge, which the server refuses it", async ({ page }) => {
  await installM37(page, gets("viewer"));
  await page.goto("/workspace");
  await expect(page.getByTestId("ws-tab-brand")).toBeVisible();
  await expect(page.getByTestId("ws-tab-knowledge")).toHaveCount(0);
});

test("the Super Admin sees the drafts of instructions with the way to them, and who decides about a text of the brand", async ({ page }) => {
  await installM37(page, {
    ...gets("admin", center({ instruction_drafts: 2 })), knowledge: KNOWLEDGE, "clients/fx-client-a": client(),
    "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a", display_name: "Fixture Client A" }], total: 1, limit: 100, offset: 0 },
    "clients/platform-operator": { ...client(), tenant_id: "platform-operator", name: "platform-operator", display_name: "Fixture Operator", brands: [] },
  });
  await page.goto("/intelligence/center?tenant=fx-client-a&brand=fx-brand-a");
  await expect(page.getByTestId("center-known").getByRole("link", { name: "Drafts of instructions" })).toHaveAttribute("href", "/prompts");
  await page.goto("/workspace?tenant=fx-client-a&brand=fx-brand-a&tab=knowledge");
  await expect(page.getByTestId("kb-role-note")).toContainText("needs this role");
});
