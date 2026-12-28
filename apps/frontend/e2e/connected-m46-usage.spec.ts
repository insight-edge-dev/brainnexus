/**
 * Mission 46: the run of the usage meter (W29) is started by a platform administrator for the client they look at. /usage is a
 * page of the platform, so a client's own people do not get it. Hermetic fixture backend with real portals; that the server lets
 * nobody else start it is proved by test_m46_usage_for_client.py.
 */
import { expect, test, type Page } from "@playwright/test";
import { MOCK_USAGE_CONTROLS } from "../src/mock/usage";
import { baseFixtures } from "./fixtures/connected-backend";
import { client, installM37, posts, summary } from "./fixtures/m37-backend";
import { m41Gets } from "./fixtures/m41-backend";
import { decision } from "./fixtures/work";

const EMPTY = { items: [], next_cursor: null, synthetic: true };
const RUN = { execution_id: "a47f506c-69a3-46cb-ac1c-5bf5a795c41e", status: "AWAITING_APPROVAL", approval_id: "0c5b1f0e-6d0f-4a53-9b56-1d5a0f6f0c11", spec_workflow_id: "W29", total_inr: "200", shares: [], escalations: [], problems: [], synthetic: true };
const gets = (who: "admin" | "editor") => ({
  ...m41Gets(who),
  brands: { ...EMPTY, items: [{ tenant_id: "fx-client-a", brand_id: "fx-brand-b", name: "Fixture Brand B", voice_summary: null, memory_item_count: 0, synthetic: true }] },
  "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a", display_name: "Fixture Client A" }], total: 1, limit: 100, offset: 0 },
  "clients/platform-operator": { ...client(), tenant_id: "platform-operator", name: "platform-operator", display_name: "Fixture Operator", brands: [] },
  "usage/controls": MOCK_USAGE_CONTROLS, "usage/rate-cards": EMPTY, "usage/records": EMPTY, "usage/runs": EMPTY,
});
const wide = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

for (const width of [1440, 390]) {
  test(`a platform administrator starts the run for the named client and brand (${width})`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const log = await installM37(page, gets("admin"), (c) => (c.method === "POST" && c.path === "platform/usage/runs" ? { status: 202, body: RUN } : undefined));
    await page.goto("/usage?tenant=fx-client-a&brand=fx-brand-b");
    const form = page.getByTestId("w29-run-form");
    await expect(form).toHaveCount(1);
    await expect(form.getByTestId("w29-for-client")).toContainText("For the brand Fixture Brand B of the client Fixture Client A."); // before it starts
    await expect(form.getByTestId("w29-for-client")).toContainText("another person approves it");
    await form.getByTestId("w29-stored-size").check();
    await expect(form.getByTestId("w29-stored-later")).toContainText("share of Fixture Brand B only");
    expect(log.calls.filter((c) => c.path === "usage/basis/stored-size")).toHaveLength(0); // what the other brands store is not asked here
    await form.getByTestId("w29-run-submit").click();
    await expect(form.getByTestId("w29-run-result")).toBeVisible();
    const [sent] = posts(log.calls, "platform/usage/runs");
    expect(sent.body).toMatchObject({ tenant_id: "fx-client-a", brand_id: "fx-brand-b", basis_from: "stored_size", allocation_basis: [] });
    expect(log.calls.filter((c) => c.method !== "GET").map((c) => c.path)).toEqual(["platform/usage/runs"]);
    expect(await wide(page)).toBeLessThanOrEqual(1);
  });
}

test("a client's own editor does not get the page, and nothing about the run is asked", async ({ page }) => {
  const log = await installM37(page, gets("editor"));
  await page.goto("/usage");
  await expect(page.locator("main h1")).toHaveText("Not part of this portal");
  await expect(page.getByTestId("w29-run-form")).toHaveCount(0);
  expect(log.calls.filter((c) => /^(platform\/)?usage\//.test(c.path))).toEqual([]);
});

// The lines the server writes for this record (test_m46_usage_for_client.py reads the same ones from it).
const RECORD = [
  "You confirm how the usage was measured and shared, not an amount. The amounts are visible to the platform only.",
  "Period: 2026-10-10T00:00:00.000Z to 2026-10-11T00:00:00.000Z.",
  "Counted: units: 3 unit (recorded in practice, nothing was ordered).",
  "Brand fx-brand-a carries 40.00 % of what the brands of the client use together; 1 other brand(s) carry the rest.",
  "Approve to accept this evidence record; reject to discard it.",
];
for (const width of [1440, 390]) {
  test(`the client's approver reads what was measured and shared, and that it is not about an amount (${width})`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const base = baseFixtures().approvals as { items: Record<string, unknown>[] };
    const step = { ...base.items[0], approval_id: "fx-approval-c1", group: "working_step", display_title: "Usage evidence (fixture)", decision: "PENDING", why_not: null,
      about: { content_id: null, execution: { kind: "workflow", id: "fx-run" }, workflow: "Usage metering", format_label: null, status_label: null, thumbnail_sha256: null, media_status: null, words: RECORD.join("\n") } };
    const card = decision({ content_id: null, group: "working_step", text: RECORD.join("\n"), title: "Usage evidence (fixture)" });
    await installM37(page, m41Gets("approver", { approvals: { ...base, items: [step], next_cursor: null, counts: null } }), (c) => (c.path === "work/decisions/fx-approval-c1" ? { body: card } : undefined));
    await page.goto("/approvals/fx-approval-c1");
    for (const line of RECORD) await expect(page.getByTestId("decision-text")).toContainText(line);
    expect(await wide(page)).toBeLessThanOrEqual(1);
    await page.goto("/approvals");
    await page.getByTestId("approval-title").first().click();
    for (const line of RECORD) await expect(page.getByTestId("approval-detail").getByTestId("approval-draft")).toContainText(line);
    expect(await wide(page)).toBeLessThanOrEqual(1);
  });
}
