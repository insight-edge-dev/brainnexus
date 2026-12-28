/**
 * Mission 46: a client's people are not led to a page that is closed for them, and a switch that only the administrator may
 * use says so beside it. With the portals of the client's administrator, an approver and the Super Admin. Synthetic fixtures.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_ADMIN, CTX_APPROVER, CTX_EDITOR, T, client, installM37, posts, summary, type Call, type Reply } from "./fixtures/m37-backend";
import { m38Gets } from "./fixtures/m38-backend";
import { m41Gets, portalMe } from "./fixtures/m41-backend";

const RUN = "00000000-0000-4000-8000-0000000b0001";
const brands = { items: [{ tenant_id: "fx-client-a", brand_id: "fx-brand-a", name: "Fixture Brand", voice_summary: null, memory_item_count: 0, synthetic: true }], next_cursor: null, synthetic: true };
const run = {
  execution_id: RUN, brand_id: "fx-brand-a", property_id: null, correlation_id: "corr-1", temporal_workflow_id: "run-1", spec_workflow_id: "W07", status: "AWAITING_APPROVAL", approval_id: "00000000-0000-4000-8000-0000000a0001",
  objective: { topic: "Spring bread" }, intent: null, plan: null, context: null, result: null, failure: null, events: [], steps: [], sanitization_notes: [], created_at: T, updated_at: T, synthetic: true,
};
const scope = {
  scope: { kind: "brand", scope_kind: "all", scope_key: "*", brand_id: "fx-brand-a", label: "Fixture Brand" },
  requested: { state: "NOT_RECORDED", effective: "NOT_RECORDED", event_id: null, actor_id: null, reason: null, recorded_at: null, inherited_off: null },
  approved: { state: "NOT_APPLICABLE" }, staged: { state: "NOT_APPLICABLE" },
  live: { state: "OFF", real_admitted: false, sandbox_work: "NOT_APPLICABLE", real_blocked_by: [], sandbox_blocked_by: [] },
};
const toggles = { tenant_id: "fx-client-a", brand_id: "fx-brand-a", generated_at: T, env: { real_execution_enabled: false, staging_shutdown: false }, scopes: [scope], events: [], rules: [] };
const snap = {
  brand_id: "fx-brand-a", audience: "team", window_days: 7, as_of: T, gates: [], measures: [], decision_cards: [], cards_meta: null, activity_stream: null, exceptions: [],
  scope: { decision: "ALLOW", reasons: [], tenant_wide: true, foreign_brand_rows: 0, enforced_by: "backend", browser_only_security: false, scope_sha256: "a".repeat(64) },
  client_view: null, client_view_status: "NONE_APPROVED", client_view_approval_id: null, last_report: null, performs_actions: false, published: false, synthetic: true,
};

async function fits(page: Page) {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
  }
}

test("settings of an automation: a client reads where the providers are chosen, without a link to that closed page", async ({ page }) => {
  await installM37(page, { ...m38Gets(CTX_EDITOR), "portal/me": portalMe("editor") });
  await page.goto("/automations/fx-auto-1");
  await page.getByTestId("settings-edit").click();
  const box = page.getByTestId("settings-providers");
  await expect(box).toContainText("is set in provider selection (platform administrators).");
  await expect(box.getByRole("link")).toHaveCount(0);
  await fits(page);
});

for (const [who, ctx, link] of [["editor", CTX_EDITOR, 0], ["admin", CTX_ADMIN, 1]] as const) {
  test(`the plan of a run: the ${who} ${link ? "is led to the page of the amounts" : "is not led to the closed page of the amounts"}`, async ({ page }) => {
    const chosen = link
      ? {
          "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a", display_name: "Fixture Client A" }], total: 1, limit: 100, offset: 0 },
          "clients/platform-operator": { ...client(), tenant_id: "platform-operator", name: "platform-operator", display_name: "Fixture Operator", brands: [] },
        }
      : {};
    await installM37(page, { ...m41Gets(who), context: ctx, ...chosen, brands, "brain/executions": { items: [run], next_cursor: null, synthetic: true }, [`brain/executions/${RUN}`]: run });
    await page.goto(link ? "/runs?tenant=fx-client-a&brand=fx-brand-a" : "/runs");
    await page.getByTestId("runs-brain-toggle").click();
    const money = page.getByTestId("ai-activity-budget");
    await expect(money).toContainText("nothing was set aside for these steps.");
    await expect(money.getByRole("link")).toHaveCount(link);
    if (!link) await expect(money).not.toContainText("The amounts are on");
  });
}

for (const [who, ctx, may] of [["editor", CTX_EDITOR, true], ["approver", CTX_APPROVER, false]] as const) {
  test(`owner toggles: ${may ? "the client's administrator records OFF" : "an approver reads who may switch, and cannot press"}`, async ({ page }) => {
    const reply = (c: Call): Reply =>
      c.method === "POST" && c.path === "owner-toggles"
        ? { status: 201, body: { event_id: "e-1", tenant_id: "fx-client-a", brand_id: "fx-brand-a", scope_kind: "all", scope_key: "*", scope: "Fixture Brand", requested: "OFF", reason: "holiday pause", actor_id: "fx-editor", created_at: T, effects: {}, created: true } }
        : undefined;
    const log = await installM37(page, { ...m41Gets(who), context: ctx, brands, "cockpit/snapshot": snap, "owner-toggles": toggles, "work-registry": { workflows: [], agents: [], abilities: [], tools: [] } }, reply);
    await page.goto("/cockpit");
    await page.getByTestId("owner-toggles-scope").selectOption({ label: "Fixture Brand" });
    await page.getByTestId("owner-toggles-reason").fill("holiday pause");
    await expect(page.getByTestId("owner-toggles-off")).toBeEnabled({ enabled: may });
    await expect(page.getByTestId("owner-toggles-on")).toBeEnabled({ enabled: may });
    if (may) {
      await expect(page.getByTestId("owner-toggles-role")).toHaveCount(0);
      await page.getByTestId("owner-toggles-off").click();
      await expect.poll(() => posts(log.calls, "owner-toggles").length).toBe(1);
      expect(posts(log.calls, "owner-toggles")[0].body).toMatchObject({ requested: "OFF", brand_id: "fx-brand-a", reason: "holiday pause" });
    } else {
      await expect(page.getByTestId("owner-toggles-role")).toContainText("needs this role: Administrator");
      expect(posts(log.calls, "owner-toggles")).toHaveLength(0);
    }
    await fits(page);
  });
}
