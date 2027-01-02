/**
 * Mission 48 (B-18): the topic queue on the calendar page and on the page of an automation. Fixture backend: what the pages say and send; the rules are
 * decided and tested in the backend (tests/test_m48_topic_queue.py).
 */
import { expect, test, type Page } from "@playwright/test";
import type { QueuedTopic, TopicAutomation, TopicList } from "../src/contracts/generated";
import { EMPTY_TOPICS, levelErrors, topicErrors, topicLines, topicsBody } from "../src/lib/topics";
import { usable } from "./fixtures/a11y";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_APPROVER, CTX_EDITOR, automation, err, installM37, m37Gets, posts, type Handler } from "./fixtures/m37-backend";
import { m38Gets, notification } from "./fixtures/m38-backend";

const T = "2026-12-31T09:00:00.000Z";
const topic = (n: number, over: Partial<QueuedTopic> = {}): QueuedTopic => ({
  topic_id: `fx-t${n}`, subject: `Subject ${n}`, language: "en", pipeline: "whatsapp", state: "proposed", state_note: null, priority: 2, use_by: null, source: "person", source_label: "a person",
  reason: "readers asked for it", refs: [], property_id: null, automation_id: null, automation_name: null, proposed_by: "fx-writer", asked_by: null, proposed_at: T, decided_by: null, decided_at: null,
  decision_note: null, run_id: null, run_status: null, run_reason: null, content_id: null, taken_at: null, used_at: null, tries: 0, may_decide: true, why_not: null, why_not_text: null,
  may_withdraw: false, may_put_back: false, may_order: false, ...over,
});
const FOUND = topic(2, { subject: "Bread dough hydration", source: "knowledge", source_label: "the approved notes", proposed_by: "system:knowledge", reason: "An approved note is about this.", refs: [{ ref: "kn:client:1", title: "Bread dough hydration", says: null, source_label: "bakery notes" }] });
const OWN = topic(3, { subject: "My own subject", may_decide: false, why_not: "OWN_WORK", why_not_text: "You proposed this subject or asked for it. Another person decides about it." });
const auto = (over: Partial<TopicAutomation> = {}): TopicAutomation => ({ automation_id: "fx-auto-1", name: "Daily bread", status: "active", source: "queue", left: 1, suggested: 3, level: null, level_to: null, level_by: null, may_set: true, ...over });
const answer = (items: QueuedTopic[], over: Partial<TopicList> = {}): TopicList => ({
  tenant_id: "fx-client-a", brand_id: "fx-brand-1", items, total: items.length, limit: 25, offset: 0, counts: { proposed: 3, approved: 1, scheduled: 0, used: 4, rejected: 1, withdrawn: 1, expired: 0 },
  can_add: true, can_decide: true, automations: [], ...over,
});

async function calendar(page: Page, list: (q: URLSearchParams) => TopicList | null, ctx: Parameters<typeof m37Gets>[0] = CTX_EDITOR, handler?: Handler) {
  const log = await installM37(page, { ...m37Gets(ctx), brands: baseFixtures().brands, "publishing/jobs": { items: [] }, "publishing/format-settings": { start: "2027-02-10", end: "2027-02-10", items: [] } }, (c, req) => {
    const own = handler?.(c, req);
    if (own) return own;
    if (c.method === "GET" && c.path === "topics") {
      const d = list(new URLSearchParams(c.search));
      return d ? { body: d } : err(403, "FORBIDDEN", "only the team of the platform plans here");
    }
    if (c.method === "GET" && c.path.startsWith("calendar/")) return { body: { items: [], counts: {}, next_cursor: null, synthetic: true } };
    return undefined;
  });
  await page.goto("/calendar?day=2027-02-10");
  await expect(page.getByTestId("calendar-filters")).toBeVisible();
  return log;
}

test("the form: one subject in each line, no limit of twenty, plain words for what is wrong", () => {
  const many = { ...EMPTY_TOPICS, lines: Array.from({ length: 150 }, (_, n) => `Subject number ${n}`).join("\n") };
  expect(topicErrors(many)).toEqual([]);
  expect(topicErrors({ ...many, lines: Array.from({ length: 201 }, (_, n) => `Subject ${n}`).join("\n") })[0]).toContain("The queue itself has no limit");
  expect(topicLines({ ...EMPTY_TOPICS, lines: " One  loaf \n\nOne loaf\nTwo loaves" })).toEqual(["One loaf", "Two loaves"]);
  expect(topicErrors({ ...EMPTY_TOPICS, lines: "ab" })[0]).toContain("3 to 200");
  expect(topicsBody({ tenant_id: null, brand_id: "b" }, { ...EMPTY_TOPICS, lines: "One loaf", only: true, kind: "shorts" }, "fx-auto-1")).toEqual({ tenant_id: null, brand_id: "b", subjects: [{ subject: "One loaf" }], pipeline: "shorts", automation_id: "fx-auto-1" });
  expect([levelErrors("", ""), levelErrors("5", "20"), levelErrors("5", "3").length, levelErrors("x", "3").length]).toEqual([[], [], 1, 1]);
});

test("subjects are added, and what was left out is said with its reason", async ({ page }) => {
  const log = await calendar(page, () => answer([]), CTX_EDITOR, (c) =>
    c.method === "POST" && c.path === "topics" ? { status: 201, body: { added: [{ topic_id: "fx-t9", subject: "Storing rye bread" }], refused: [{ subject: "Feeding a starter", code: "ALREADY_PLANNED", why: "This subject is planned already or was made before.", same_as: "Feed the starter" }] } } : undefined);
  await expect(page.getByTestId("topics-empty")).toContainText("No subject waits for a decision.");
  await page.getByTestId("topics-new").click();
  await page.getByTestId("topics-lines").fill("Storing rye bread\nFeeding a starter");
  await page.getByTestId("topics-reason").fill("asked in the shop");
  await page.getByTestId("topics-submit").click();
  await expect(page.getByTestId("topics-done")).toContainText("1 subject was added. Another person approves it");
  await expect(page.getByTestId("topics-left-out")).toContainText("Feeding a starter: This subject is planned already or was made before. It is the same as “Feed the starter”.");
  expect(posts(log.calls, "topics")[0].body).toMatchObject({ brand_id: "fx-brand-1", reason: "asked in the shop", subjects: [{ subject: "Storing rye bread" }, { subject: "Feeding a starter" }] });
});

test("only the chosen subjects are approved; the own one cannot be chosen; reason and sources are shown", async ({ page }) => {
  const log = await calendar(page, () => answer([topic(1), FOUND, OWN]), CTX_APPROVER, (c) => (c.method === "POST" && c.path === "topics/decisions" ? { body: { decision: "approved", done: ["fx-t1", "fx-t2"], refused: [] } } : undefined));
  const rows = page.getByTestId("topics-row");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(1)).toContainText("suggested by the program from the approved notes");
  await rows.nth(1).getByText("Rests on 1 source").click();
  await expect(rows.nth(1).getByTestId("topics-refs")).toContainText("bakery notes");
  await expect(rows.nth(2).getByTestId("topics-pick")).toBeDisabled();
  await expect(rows.nth(2).getByTestId("topics-approve")).toBeDisabled();
  await expect(rows.nth(2)).toContainText("Another person decides about it.");
  await expect(page.getByTestId("topics-approve-picked")).toHaveCount(0);
  await rows.nth(0).getByTestId("topics-pick").check();
  await rows.nth(1).getByTestId("topics-pick").check();
  await page.getByTestId("topics-approve-picked").click();
  await expect(page.getByTestId("topics-dialog")).toContainText("Every piece still needs its own approval");
  await expect(page.getByTestId("topics-dialog")).toContainText("Bread dough hydration");
  await page.getByTestId("topics-dialog-reason").fill("both are fine");
  await page.getByTestId("topics-dialog-submit").click();
  await expect(page.getByTestId("topics-done")).toContainText("2 subjects were approved");
  expect(posts(log.calls, "topics/decisions")[0].body).toMatchObject({ topic_ids: ["fx-t1", "fx-t2"], decision: "approved", note: "both are fine" });
  await usable(page, "/calendar");
});

test("the order, taking one out, using one again, and the pages of a long queue", async ({ page }) => {
  const waiting = topic(4, { subject: "In the line", state: "approved", may_decide: false, decided_by: "fx-second", may_order: true, may_withdraw: true });
  const stopped = topic(5, { subject: "Its run stopped", state: "scheduled", may_decide: false, decided_by: "fx-second", run_id: "fx-run-9", run_automation_id: "fx-auto-1", run_status: "failed", may_put_back: true, may_withdraw: true });
  const log = await calendar(page, (q) => (q.get("state") === "approved" ? answer([waiting], { total: 60 }) : q.get("state") === "scheduled" ? answer([stopped]) : answer([])), CTX_EDITOR, (c) => (c.method === "POST" ? { body: waiting } : undefined));
  await page.getByTestId("topics-tab-approved").click();
  await page.getByRole("button", { name: "Move In the line up" }).click();
  await expect.poll(() => posts(log.calls, "topics/fx-t4/order").length).toBe(1);
  await page.getByTestId("topics-priority").selectOption("1");
  await expect.poll(() => posts(log.calls, "topics/fx-t4/order").map((c) => c.body)).toMatchObject([{ move: "up" }, { priority: 1 }]);
  await page.getByTestId("topics-pager-next").click();
  await expect.poll(() => log.calls.some((c) => c.path === "topics" && c.search.includes("offset=25"))).toBe(true);
  await page.getByTestId("topics-withdraw").click();
  await page.getByTestId("topics-dialog-reason").fill("said enough");
  await page.getByTestId("topics-dialog-submit").click();
  await expect.poll(() => posts(log.calls, "topics/fx-t4/withdraw")[0]?.body).toMatchObject({ note: "said enough" });
  await page.getByTestId("topics-tab-scheduled").click();
  await expect(page.getByTestId("topics-run")).toHaveAttribute("href", /\/automations\/fx-auto-1\/runs\/fx-run-9/);
  await page.getByTestId("topics-put-back").click();
  await expect.poll(() => posts(log.calls, "topics/fx-t5/put-back").length).toBe(1);
});

test("the level of an automation is stored, and the program is asked for suggestions now", async ({ page }) => {
  const log = await calendar(page, () => answer([], { automations: [auto()] }), CTX_EDITOR, (c) =>
    c.method === "PUT" && c.path === "topics/automations/fx-auto-1/level" ? { body: auto({ level: 5, level_to: 20 }) }
      : c.method === "POST" && c.path.endsWith("/suggestions") ? { body: { automation_id: "fx-auto-1", ready: 1, waiting: 3, level: 5, level_to: 20, added: [], refused: [], reason: "the approved notes hold no further subject." } } : undefined);
  const level = page.getByTestId("topics-level");
  await level.getByText("1 subject is left, 3 wait for a decision.").click();
  await page.getByTestId("topics-level-from").fill("5");
  await expect(page.getByTestId("topics-level-errors")).toContainText("Up to how many");
  await page.getByTestId("topics-level-to").fill("20");
  await page.getByTestId("topics-level-save").click();
  await expect(page.getByTestId("topics-done")).toContainText("Below 5 approved subjects the program looks for new ones. They wait for a person.");
  expect(log.calls.find((c) => c.method === "PUT")?.body).toMatchObject({ level: 5, level_to: 20 });
  if (!(await page.getByTestId("topics-suggest").isVisible())) await level.locator("summary").click();
  await page.getByTestId("topics-suggest").click();
  await expect(page.getByTestId("topics-done")).toContainText("No new subject was found. The approved notes hold no further subject.");
});

test("a client does not see the queue", async ({ page }) => {
  await calendar(page, () => null);
  await expect(page.getByTestId("topics")).toHaveCount(0);
});

test("the page of an automation shows its queue and why the last start made nothing", async ({ page }) => {
  const a = automation() as Record<string, unknown> & { schedules?: Record<string, unknown>[] };
  const schedule = { schedule_id: "fx-s1", kind: "daily", spec: { times: ["09:00"] }, timezone: "UTC", status: "active", version: 1, next_run_at: T, missed_policy: "skip", missed: null, last_skipped: { at: T, code: "NO_APPROVED_TOPIC", why: "x" } };
  await installM37(page, { ...m37Gets(CTX_EDITOR), "automations/fx-auto-1": { ...a, status: "active", schedules: [schedule], subjects: { source: "queue", left: 0, held_back: 0, suggested: 2 } }, topics: answer([topic(1, { may_decide: false, why_not: "ROLE", why_not_text: "Approving needs a person of this client who may approve." })], { automations: [auto({ left: 0 })] }) });
  await page.goto("/automations/fx-auto-1");
  await expect(page.getByTestId("auto-subjects")).toContainText("No new subject is left among the approved subjects of this brand.");
  await expect(page.getByTestId("auto-subjects")).toContainText("2 subjects wait for a decision below.");
  await expect(page.getByTestId("sched-last-skipped")).toContainText("No approved subject is left");
  await expect(page.getByTestId("topics")).toContainText("This automation takes the first approved subject at each start.");
  await page.getByTestId("topics-new").click();
  await expect(page.getByTestId("topics-only")).toBeChecked();
});

test("a notice about the subjects opens the place where they are decided", async ({ page }) => {
  const notice = (id: string, kind: string, subject_type: string, subject_id: string) => ({ ...notification(id, false), kind, title: "Subjects", subject_type, subject_id, brand_id: "fx-brand-a" });
  await installM37(page, { ...m38Gets(CTX_EDITOR), "clients/fx-client-a/notifications": { items: [notice("fx-1", "topics.empty", "automation", "fx-auto-1"), notice("fx-2", "topics.proposed", "topic_queue", "fx-t1"), notification("fx-3", false)], total: 3 } });
  await page.goto("/workspace?tab=notifications");
  const rows = page.getByTestId("ntf-row");
  await expect(rows.nth(0).getByTestId("ntf-open-topics")).toHaveAttribute("href", /^\/automations\/fx-auto-1/);
  await expect(rows.nth(1).getByTestId("ntf-open-topics")).toHaveAttribute("href", "/calendar?brand=fx-brand-a");
  await expect(rows.nth(2).getByTestId("ntf-open-topics")).toHaveCount(0);
});
