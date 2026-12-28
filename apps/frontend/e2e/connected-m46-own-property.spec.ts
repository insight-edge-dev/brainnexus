/**
 * Mission 46: somebody limited to one property. What belongs to the whole brand or to another property stays readable, its buttons are closed
 * and the page says why, before somebody tries. Fixture backend; what counts is decided in the backend (tests/test_m46_own_property.py).
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { baseFixtures } from "./fixtures/connected-backend";
import { ACCOUNTS, CTX_EDITOR, RUNS, account, automation, installM37, m37Gets, posts } from "./fixtures/m37-backend";
import { m41Gets } from "./fixtures/m41-backend";

const MINE = "fx-prop-a", OTHER = "fx-prop-b", DAY = "2027-02-10", T = "2026-12-20T09:00:00.000Z";
const LIMITED = { ...CTX_EDITOR, limited_to_property: MINE };
const BRAND = "This belongs to the whole brand; somebody with access to the whole brand changes it.";
const THEIRS = "This works through an account that does not belong to your property. Somebody who works for the whole brand looks after it.";

const entry = (id: string, property_id: string | null) => ({
  angle: null, approval_id: null, brand_id: "fx-brand-1", category: "education", channel_id: "fx-wa", content_execution_id: null, created_at: T, created_by: "x", decision_sha256: null, entry_id: id, financial: false,
  format: "text_post", knowledge_item_ids: [], language: null, last_error: null, media_status: null, plan_approval_id: null, planned_date: DAY, platform: "whatsapp", priority: 1, property_id, schedule_execution_id: null,
  scheduled_at_utc: `${DAY}T09:00:00.000Z`, slot_local: "09:00", source: "manual", source_execution_id: null, status: "PLANNED", synthetic: true, test_run: false, timezone: "UTC", topic: `Topic ${id}`, topic_key: id,
  trend_score: null, updated_at: T, version: 3, workflow_id: "W12", conflicts: [], time_passed: false, publication_planned_for: null, publication_progress: null,
});
const ENTRIES = [entry("fx-mine", MINE), entry("fx-other", OTHER), entry("fx-brand", null)];
const job = (n: string, property_id: string | null) => ({
  job_id: `${n.repeat(8)}-2222-4333-8444-555555555555`, brand_id: "fx-brand-1", platform: "whatsapp", account_id: "fx-acc", format: "text", content: { text: `Update ${n}` }, state: "PENDING", property_id,
  not_before: `${DAY}T10:00:00.000Z`, updated_at: T, created_at: T, content_id: null, progress: { key: "PLANNED", label: "Planned", text: "Planned. Nothing is published." }, version: 1,
});
const PAGES = [MINE, OTHER].map((id) => ({ property_id: id, name: `Fixture ${id}`, kind: "website", status: "active" }));

async function calendar(page: Page, ctx: unknown) {
  const log = await installM37(page, { ...m37Gets(ctx), brands: baseFixtures().brands, "publishing/jobs": { items: [job("1", MINE), job("2", OTHER), job("3", null)] }, "publishing/format-settings": { start: DAY, end: DAY, items: [] } }, (c) => {
    if (c.method === "POST" && c.path === "calendar/entries") return { status: 201, body: entry("fx-new", MINE) };
    if (c.method !== "GET" || !c.path.startsWith("calendar/")) return undefined;
    if (c.path === "calendar/entries") return { body: { items: ENTRIES, counts: {}, next_cursor: null, synthetic: true } };
    if (c.path === "calendar/config") return { body: { items: [{ channel_id: "fx-wa", platform: "whatsapp", label: "Fixture WhatsApp", posts_per_week: 3, timezone: "UTC", slots: ["09:00"], min_gap_minutes: 60, quiet_from: null, quiet_to: null, source: "default", updated_by: null, version: 0 }], pages: PAGES, synthetic: true } };
    if (c.path === "calendar/active-times") return { body: { items: [] } };
    if (c.path === "calendar/slot") return { body: { channel_id: "fx-wa", timezone: "UTC", scheduled_at_utc: `${DAY}T09:00:00.000Z`, notes: [], past: false, min_gap_minutes: 60, taken: false, conflicts: [] } };
    const e = ENTRIES.find((x) => c.path === `calendar/entries/${x.entry_id}`);
    return e ? { body: { entry: e, events: [], schedules: [], synthetic: true } } : { body: { items: [], next_cursor: null, synthetic: true } };
  });
  await page.goto(`/calendar?day=${DAY}`);
  await expect(page.getByTestId("calendar-entry")).toHaveCount(3);
  return log;
}

test("calendar: own entries are changed, those of others and of the brand are read; posting times stay with the brand", async ({ page }) => {
  const log = await calendar(page, LIMITED);
  for (const [i, why] of [[1, "You work for one property"], [2, "This belongs to the whole brand"]] as const) {
    await page.getByTestId("calendar-entry").nth(i).click();
    await expect(page.getByTestId("detail-block")).toContainText(why);
    for (const id of ["generate-button", "move-button", "cancel-entry-button"]) await expect(page.getByTestId(id), id).toBeDisabled();
  }
  await usable(page, "calendar-of-one-property");
  await page.getByTestId("calendar-entry").first().click();
  await expect(page.getByTestId("cancel-entry-button")).toBeEnabled();
  await expect(page.getByTestId("detail-block")).toHaveCount(0);
  const rows = page.getByTestId("calendar-publication");
  await expect(rows.nth(0).getByTestId("publication-cancel")).toBeEnabled();
  for (const i of [1, 2]) {
    await expect(rows.nth(i).getByTestId("publication-cancel")).toBeDisabled();
    await expect(rows.nth(i).getByTestId("publication-not-yours")).toBeVisible();
  }
  await expect(page.getByTestId("config-block")).toContainText("This belongs to the whole brand");
  await expect(page.getByTestId("config-row").getByRole("button", { name: "Edit" })).toBeDisabled();
  await expect(page.getByTestId("entry-page")).toHaveCount(0); // nothing to choose: the server takes theirs
  await page.getByTestId("calendar-add-entry").getByLabel("Topic", { exact: true }).fill("Look at the spread first");
  await page.getByTestId("add-entry-button").click();
  await expect.poll(() => posts(log.calls, "calendar/entries").length).toBe(1);
});

test("calendar: a person of the whole brand changes all of it", async ({ page }) => {
  await calendar(page, CTX_EDITOR);
  await page.getByTestId("calendar-entry").nth(2).click();
  await expect(page.getByTestId("cancel-entry-button")).toBeEnabled();
  await expect(page.getByTestId("config-row").getByRole("button", { name: "Edit" })).toBeEnabled();
  for (const id of ["detail-block", "config-block", "publication-not-yours"]) await expect(page.getByTestId(id), id).toHaveCount(0);
});

const closed = async (page: Page, ids: string[]) => {
  for (const id of ids) await expect(page.getByTestId(id).first(), id).toBeDisabled();
};
const accounts = { ...ACCOUNTS, items: [{ ...account("fx-acc-mine", "whatsapp", "connected_synthetic", "ENABLED_PLANNING"), property_id: MINE }, { ...account("fx-acc-other", "whatsapp", "connected_synthetic", "ENABLED_PLANNING"), property_id: OTHER }] };

test("automation through an account of another property: read only, with the reason", async ({ page }) => {
  const a = automation({ not_yours: THEIRS, names_accounts: true });
  const auto = { ...a, versions: a.versions.map((v) => (v.version === 2 ? { ...v, may_decide: false, why_not: "OTHER_PROPERTY" } : v)), schedules: a.schedules.map((s) => ({ ...s, not_yours: THEIRS })) };
  await installM37(page, { ...m37Gets(LIMITED), accounts, "automations/fx-auto-1": auto, "automations/runs": { ...RUNS, items: RUNS.items.map((r) => ({ ...r, not_yours: THEIRS })) } });
  await page.goto("/automations/fx-auto-1");
  await expect(page.getByTestId("auto-author-note")).toContainText(THEIRS);
  await closed(page, ["auto-archived", "auto-clone", "ver-validate", "ver-approve", "settings-edit", "sched-pause", "sched-submit", "run-test", "run-cancel", "run-retry"]);
  await expect(page.getByTestId("ver-approver-note")).toContainText(THEIRS);
  await expect(page.getByTestId("sched-not-yours")).toHaveText(THEIRS);
  await expect(page.getByTestId("own-account-hint")).toHaveCount(0);
  await usable(page, "automation-of-another-property");
  await page.goto("/automations/fx-auto-1/editor");
  await expect(page.getByTestId("editor-role-note")).toContainText(THEIRS);
});

test("automation of the whole brand: with an own account its schedule and a test run are theirs", async ({ page }) => {
  await installM37(page, { ...m37Gets(LIMITED), accounts, "automations/fx-auto-1": automation({ not_yours: BRAND, names_accounts: false }) });
  await page.goto("/automations/fx-auto-1");
  await closed(page, ["auto-archived", "sched-submit", "run-test"]);
  await expect(page.getByTestId("sched-note")).toContainText(BRAND);
  await expect(page.getByTestId("own-account-hint")).toHaveCount(2);
  for (const [card, button] of [["auto-schedules", "sched-submit"], ["auto-run-now", "run-test"]] as const) {
    const pick = page.getByTestId(card).getByLabel("Account (optional)");
    await expect(pick.locator("option")).toHaveCount(2); // none, and the one of their property
    if (card === "auto-schedules") await page.getByTestId("sched-tz").fill("UTC");
    await pick.selectOption("fx-acc-mine");
    await expect(page.getByTestId(button)).toBeEnabled();
  }
  await expect(page.getByTestId("own-account-hint")).toHaveCount(0);
  await expect(page.getByTestId("auto-archived")).toBeDisabled();
});

test("a new automation needs an account of the own property", async ({ page }) => {
  await installM37(page, { ...m37Gets(LIMITED), accounts });
  await page.goto("/automations");
  await page.getByTestId("auto-create-open").click();
  await page.getByTestId("auto-template").first().click();
  await page.getByTestId("auto-name").fill("Daily tips");
  await expect(page.getByTestId("auto-create")).toContainText("Choose an account of your property");
  await expect(page.getByTestId("auto-create-submit")).toBeDisabled();
  await expect(page.getByTestId("auto-create")).not.toContainText("fx-acc-other");
});

test("accounts: only those of the own property are changed", async ({ page }) => {
  await installM37(page, { ...m37Gets(LIMITED), accounts });
  await page.goto("/workspace");
  await page.getByTestId("ws-tab-accounts").click();
  const row = (id: string) => page.locator(`[data-testid="acc-row"][data-account="${id}"]`);
  await expect(row("fx-acc-mine").getByTestId("acc-edit")).toBeEnabled();
  await expect(row("fx-acc-mine").getByTestId("acc-not-yours")).toHaveCount(0);
  for (const id of ["acc-edit", "acc-suspend", "acc-transition"]) await expect(row("fx-acc-other").getByTestId(id), id).toBeDisabled();
  await expect(row("fx-acc-other").getByTestId("acc-not-yours")).toContainText("does not belong to your property");
  await usable(page, "accounts-of-one-property");
});

test("live broadcasts belong to the brand: read, no button, and the reason", async ({ page }) => {
  await installM37(page, m41Gets("editor", { "content/posts/broadcasts": { brand_id: "fx-brand-a", plans: [], can_change: false, can_check: false, why_not: BRAND, recordings: [] } }));
  await page.goto("/content/posts");
  await expect(page.getByTestId("broadcasts-why-not")).toHaveText(BRAND);
  await expect(page.getByTestId("broadcast-new")).toHaveCount(0);
});

const OFF = { tenant_id: "fx-client-a", brand_id: "fx-brand-a", active: false, fence: 3, version: 4, reason: null, taken_at: null, taken_by: null, released_at: null, released_by: null, runs_held: null, approvals_revoked: null };
const EVERY_ROLE = { ...CTX_EDITOR, roles: [...CTX_EDITOR.roles, "tenant_admin"] };

test("manual control and the start of all due runs belong to the whole brand", async ({ page }) => {
  const mine = automation({ not_yours: null, names_accounts: true });
  for (const state of [OFF, { ...OFF, active: true, taken_by: "fx-editor", taken_at: T, reason: "A check" }]) {
    await installM37(page, { ...m37Gets({ ...EVERY_ROLE, limited_to_property: MINE }), accounts, "automations/fx-auto-1": mine, "automations/takeovers/fx-brand-a": state });
    await page.goto("/automations/fx-auto-1");
    await closed(page, [state.active ? "takeover-release" : "takeover-take", "run-tick"]);
    for (const id of ["takeover-role-note", "runner-note"]) await expect(page.getByTestId(id), id).toContainText("This belongs to the whole brand.");
    await expect(page.getByTestId("run-test")).toBeEnabled(); // a run of an automation of their own property stays theirs
  }
  await usable(page, "takeover-of-one-property");
});

test("somebody of the whole brand takes control and starts the due runs", async ({ page }) => {
  await installM37(page, { ...m37Gets(EVERY_ROLE), accounts, "automations/fx-auto-1": automation(), "automations/takeovers/fx-brand-a": OFF });
  await page.goto("/automations/fx-auto-1");
  for (const id of ["takeover-take", "run-tick"]) await expect(page.getByTestId(id), id).toBeEnabled();
  for (const id of ["takeover-role-note", "runner-note"]) await expect(page.getByTestId(id), id).toHaveCount(0);
});
