/**
 * Mission 37 connected pages against a hermetic stateful fixture backend (project "connected-fixtures"):
 * Platform admin (/platform, /platform/clients, client detail, /platform/plans), client workspace (/workspace) and
 * Automation Studio (/automations, detail, workflow editor). Every action must reach the BFF with the documented
 * method, path and body; backend refusal codes must be surfaced; role-hidden controls must be disabled with a
 * reason; nothing may leave loopback. Fixtures are synthetic; none of this is evidence of backend behaviour.
 */
import { expect, test, type Page } from "@playwright/test";
import {
  CTX_ADMIN,
  CTX_APPROVER,
  CTX_EDITOR,
  CTX_VIEWER,
  OVERVIEW,
  USAGE,
  VALID,
  account,
  automation,
  client,
  err,
  installM37,
  m37Gets,
  posts,
  run,
  summary,
} from "./fixtures/m37-backend";

/** Mission 43: the editor draws on the shared canvas; its nodes and connections are focusable elements with these ids. */
const flowNode = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);

test.describe("Super Admin dashboard", () => {
  test("/platform renders reported KPIs; an absent field is 'not reported', never 0", async ({ page }) => {
    const ov = structuredClone(OVERVIEW) as unknown as Record<string, Record<string, unknown>>;
    delete ov.totals.failed_runs;
    delete ov.governance.commercial_activation;
    const log = await installM37(page, { ...m37Gets(CTX_ADMIN), "platform/overview": ov });
    await page.goto("/platform");
    await expect(page.getByTestId("kpi-clients-total")).toContainText("3");
    await expect(page.getByTestId("kpi-clients-total")).toContainText("1 suspended");
    await expect(page.getByTestId("kpi-provider")).toContainText("42");
    await expect(page.getByTestId("kpi-provider")).toContainText("0 real");
    await expect(page.getByTestId("kpi-failed")).toContainText("not reported");
    await expect(page.getByTestId("gov-production")).toHaveText("HOLD");
    await expect(page.getByTestId("gov-live")).toHaveText("OFF");
    await expect(page.getByTestId("gov-commercial")).toHaveText("not reported");
    await expect(page.getByTestId("credits-allocated")).toHaveText("3 credits");
    await expect(page.getByTestId("audit-row")).toHaveCount(1);
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
    expect(log.external).toEqual([]);
  });

  test("/platform on a wide screen: seven figures stand in rows of four and three; earlier events unfold", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const ov = structuredClone(OVERVIEW) as unknown as Record<string, unknown[]>;
    ov.recent_audit = Array.from({ length: 9 }, () => ov.recent_audit[0]);
    await installM37(page, { ...m37Gets(CTX_ADMIN), "platform/overview": ov });
    await page.goto("/platform");
    await expect(page.getByTestId("kpi-clients-total")).toContainText("3");
    const tops = await page.getByTestId("platform-kpis").locator("> *").evaluateAll((all) => all.map((e) => Math.round(e.getBoundingClientRect().top)));
    expect(tops.filter((t) => t === tops[0])).toHaveLength(4);
    expect(new Set(tops).size).toBe(2);
    await expect(page.getByTestId("audit-row").filter({ visible: true })).toHaveCount(6);
    await page.getByTestId("audit-more").locator("summary").click();
    await expect(page.getByTestId("audit-row").filter({ visible: true })).toHaveCount(9);
  });

  test("/platform refused for a non-admin principal shows the backend code", async ({ page }) => {
    await installM37(page, m37Gets(CTX_EDITOR), (c) => (c.path === "platform/overview" ? err(403, "PLATFORM_ADMIN_REQUIRED", "role 'platform_admin' required") : undefined));
    await page.goto("/platform");
    // Mission 38 closure: a 403 is an authorization decision, shown as "not permitted" (not a connection error).
    await expect(page.getByTestId("access-denied")).toContainText("platform_admin");
    await expect(page.getByTestId("access-denied")).toContainText("PLATFORM_ADMIN_REQUIRED");
    await expect(page.getByTestId("access-denied")).toContainText("You cannot open this");
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
    await expect(page.getByTestId("retry-button")).toHaveCount(0);
  });
});

test.describe("client management", () => {
  test("list: search, status filter and paging reach the backend", async ({ page }) => {
    const log = await installM37(page, m37Gets(CTX_ADMIN), (c) =>
      c.method === "GET" && c.path === "platform/clients"
        ? { body: { items: [summary(1), summary(2, "suspended")], total: 30, limit: 25, offset: Number(new URLSearchParams(c.search).get("offset") ?? 0) } }
        : undefined,
    );
    await page.goto("/platform/clients");
    await expect(page.getByTestId("client-row")).toHaveCount(2);
    await expect(page.getByTestId("clients-pager-range")).toHaveText("1–25 of 30");
    await page.getByTestId("clients-pager-next").click();
    await expect(page.getByTestId("clients-pager-range")).toHaveText("26–30 of 30");
    await page.getByTestId("clients-search").fill("acme");
    await page.getByTestId("clients-search-submit").click();
    await page.getByTestId("clients-status").selectOption("suspended");
    await expect.poll(() => log.calls.some((c) => c.path === "platform/clients" && c.search.includes("q=acme") && c.search.includes("status=suspended") && c.search.includes("offset=0"))).toBe(true);
    expect(log.calls.some((c) => c.path === "platform/clients" && c.search.includes("offset=25"))).toBe(true);
  });

  test("onboarding: steps validate, the POST body is the reviewed draft, LIMIT_EXCEEDED is explained", async ({ page }) => {
    let attempt = 0;
    const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
      if (c.method === "POST" && c.path === "platform/clients") {
        attempt += 1;
        return attempt === 1 ? err(422, "LIMIT_EXCEEDED", "client limit reached") : { status: 201, body: { ...client("onboarding", 0), tenant_id: "acme-finance" } };
      }
      return undefined;
    });
    await page.goto("/platform/clients");
    await page.getByTestId("onboard-open").click();
    await expect(page.getByTestId("onboard-next")).toBeDisabled();
    await page.getByTestId("onboard-tenant-id").fill("Acme Finance!");
    await expect(page.getByTestId("onboard-errors")).toContainText("Client id");
    await page.getByTestId("onboard-tenant-id").fill("acme-finance");
    await page.getByTestId("onboard-name").fill("Acme Finance");
    await page.getByTestId("onboard-next").click();
    await page.getByTestId("onboard-plan").selectOption("fx-plan-std");
    await page.getByTestId("onboard-next").click();
    await page.getByTestId("onboard-add-brand").click();
    await page.getByTestId("onboard-brand-id").fill("acme-main");
    await page.getByTestId("onboard-brand-name").fill("Acme Main");
    await page.getByTestId("onboard-next").click();
    await page.getByTestId("onboard-max_concurrent_runs").fill("500");
    await expect(page.getByTestId("onboard-errors")).toContainText("0 to 100");
    await page.getByTestId("onboard-max_concurrent_runs").fill("2");
    await page.getByTestId("onboard-next").click();
    await expect(page.getByTestId("onboard-review")).toContainText("acme-main");
    await page.getByTestId("onboard-submit").click();
    await expect(page.getByTestId("onboard-error")).toHaveAttribute("data-code", "LIMIT_EXCEEDED");
    await expect(page.getByTestId("onboard-error")).toContainText("plan limit");
    await page.getByTestId("onboard-submit").click();
    await expect(page.getByTestId("onboard-done")).toContainText("acme-finance");
    const body = posts(log.calls, "platform/clients")[0].body as Record<string, unknown>;
    expect(body).toMatchObject({ tenant_id: "acme-finance", display_name: "Acme Finance", plan_id: "fx-plan-std", brands: [{ brand_id: "acme-main", name: "Acme Main", regulated: false }], max_concurrent_runs: 2, credit_allocation_microcredits: 0 });
    expect(body).not.toHaveProperty("max_brands");
  });

  test("detail: lifecycle actions need a reason, send expected_version and surface VERSION_CONFLICT", async ({ page }) => {
    const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
      if (c.path === "platform/clients/fx-client-a/status") return err(409, "VERSION_CONFLICT", "client changed since it was read");
      if (c.path === "platform/clients/fx-client-a/limits") return { body: client() };
      return undefined;
    });
    await page.goto("/platform/clients/fx-client-a");
    await expect(page.getByTestId("client-detail")).toHaveAttribute("data-status", "active");
    await expect(page.getByTestId("lifecycle-archived")).toHaveCount(0);
    await expect(page.getByTestId("client-paid")).toHaveText("OFF");
    await page.getByTestId("lifecycle-suspended").click();
    const dlg = page.getByTestId("lifecycle-dialog");
    await expect(dlg).toBeVisible();
    await expect(page.getByTestId("lifecycle-dialog-submit")).toBeDisabled();
    await page.getByTestId("lifecycle-dialog-reason").fill("fixture overdue review");
    await page.getByTestId("lifecycle-dialog-submit").click();
    await expect(page.getByTestId("lifecycle-error")).toHaveAttribute("data-code", "VERSION_CONFLICT");
    await expect(page.getByTestId("lifecycle-error")).toContainText("Reload");
    expect(posts(log.calls, "platform/clients/fx-client-a/status")[0].body).toEqual({ status: "suspended", reason: "fixture overdue review", expected_version: 3 });
    await expect(page.getByTestId("lifecycle-row")).toHaveCount(1);
    await page.getByTestId("limit-max_accounts").fill("40");
    await page.getByTestId("limits-save").click();
    await expect(page.getByTestId("limits-done")).toBeVisible();
    expect(posts(log.calls, "platform/clients/fx-client-a/limits", "PUT")[0].body).toMatchObject({ expected_version: 4, max_accounts: 40 });
  });

  test("plans: limits only, the price is entered under Prices and plans; save uses expected_version", async ({ page }) => {
    const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => (c.method === "PUT" && c.path === "platform/plans" ? { body: { ...(c.body as object), price_status: "PENDING_OWNER", version: 3, entitlements: {}, description: null } } : undefined));
    await page.goto("/platform/plans");
    await expect(page.getByTestId("plan-price-status")).toHaveAttribute("href", "/platform/commercial/prices");
    await page.getByTestId("plan-edit").click();
    await expect(page.getByTestId("plan-form").locator("input")).not.toHaveCount(0);
    await expect(page.getByTestId("plan-form").getByLabel(/price/i)).toHaveCount(0);
    await page.getByTestId("plan-max_accounts").fill("12");
    await page.getByTestId("plan-save").click();
    await expect.poll(() => posts(log.calls, "platform/plans", "PUT").length).toBe(1);
    expect(posts(log.calls, "platform/plans", "PUT")[0].body).toMatchObject({ plan_id: "fx-plan-std", expected_version: 2, limits: { max_brands: 5, max_accounts: 12 } });
    await expect(page.locator("main")).not.toContainText(/₹|\$\d|USD|INR/);
  });
});

test.describe("client workspace", () => {
  test("switcher lists only the principal's memberships; brand settings PATCH with expected_version", async ({ page }) => {
    const log = await installM37(page, m37Gets(CTX_EDITOR), (c) => (c.method === "PATCH" ? { body: { ...client().brands[0], name: "Renamed", version: 3 } } : undefined));
    await page.goto("/workspace");
    await expect(page.getByTestId("scope-bar-brand").locator("option")).toHaveCount(2);
    await expect(page.getByTestId("scope-bar-tenant")).toHaveCount(0); // one organization: nothing to choose
    await expect(page.getByTestId("ws-paid")).toHaveText("OFF");
    await page.getByTestId("ws-tab-brand").click();
    await page.getByTestId("brand-name").fill("Renamed");
    await page.getByTestId("brand-save").click();
    await expect.poll(() => posts(log.calls, "clients/fx-client-a/brands/fx-brand-a", "PATCH").length).toBe(1);
    expect(posts(log.calls, "clients/fx-client-a/brands/fx-brand-a", "PATCH")[0].body).toEqual({ expected_version: 2, name: "Renamed" });
  });

  test("accounts: disabled platforms carry their reason; raw tokens refused client-side; SECRET_REFUSED surfaced; status needs a reason", async ({ page }) => {
    const log = await installM37(page, m37Gets(CTX_EDITOR), (c) => {
      if (c.method === "POST" && c.path === "accounts") return err(422, "SECRET_REFUSED", "handle looks like a credential; store a vault:// reference only");
      if (c.path === "accounts/fx-acc-yt/status") return { body: account("fx-acc-yt", "youtube", "pending_authorization", "ENABLED_PLANNING", 2) };
      return undefined;
    });
    await page.goto("/workspace");
    await page.getByTestId("ws-tab-accounts").click();
    await expect(page.getByTestId("acc-row")).toHaveCount(2);
    await expect(page.getByTestId("acc-filter-status").locator("option")).toHaveText(["All", "Draft", "Waits for its owner", "Connected for testing", "Paused", "Switched off", "Archived"]);
    await expect(page.locator("main")).not.toContainText(/connected synthetic|vault:\/\/ only|credential reference/i);
    await expect(page.locator('[data-account="fx-acc-ig"] [data-testid="platform-state"]')).toContainText("Disabled by client scope");
    for (const width of process.env.BN_E2E_SHOTS ? [390, 1440] : []) {
      await page.setViewportSize({ width, height: 900 });
      await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/accounts-${width}.png`, fullPage: true });
    }
    await page.getByTestId("acc-platform").selectOption("instagram");
    await expect(page.getByTestId("acc-platform-reason")).toContainText("other_platforms_off");
    await page.getByTestId("acc-platform").selectOption("youtube");
    await page.getByTestId("acc-handle").fill("@fixture");
    await page.getByTestId("acc-name").fill("Fixture channel");
    await page.getByTestId("acc-cred").fill("sk-" + "abcdefghijklmnopqrstuvwx");
    await expect(page.getByTestId("acc-errors")).toContainText("looks like a password or key");
    await expect(page.getByTestId("acc-submit")).toBeDisabled();
    await page.getByTestId("acc-cred").fill("vault://clients/fx/youtube/main");
    await page.getByTestId("acc-submit").click();
    await expect(page.getByTestId("acc-create-error")).toHaveAttribute("data-code", "SECRET_REFUSED");
    const body = posts(log.calls, "accounts")[0].body as Record<string, unknown>;
    expect(body).toMatchObject({ brand_id: "fx-brand-a", platform: "youtube", credential_ref: "vault://clients/fx/youtube/main", approval_required: true });
    await page.locator('[data-account="fx-acc-yt"] [data-testid="acc-transition"]').selectOption("pending_authorization");
    await expect(page.getByTestId("acc-transition-dialog-submit")).toBeDisabled();
    await page.getByTestId("acc-transition-dialog-reason").fill("ready for authorization");
    await page.getByTestId("acc-transition-dialog-submit").click();
    await expect(page.getByTestId("acc-status-done")).toContainText("Account fx-acc-yt is now: waits for its owner.");
    expect(posts(log.calls, "accounts/fx-acc-yt/status")[0].body).toEqual({ status: "pending_authorization", reason: "ready for authorization", expected_version: 1 });
  });

  test("client viewer: write controls are disabled with the role reason", async ({ page }) => {
    const gets = m37Gets(CTX_VIEWER);
    await installM37(page, gets);
    await page.goto("/workspace");
    await expect(page.getByTestId("scope-bar")).toHaveText(/^Brand Fixture Brand/); // one brand: nothing to choose
    await page.getByTestId("ws-tab-accounts").click();
    await expect(page.getByTestId("acc-role-note")).toContainText("You have: Read-only");
    await expect(page.getByTestId("acc-submit")).toBeDisabled();
    await expect(page.getByTestId("acc-edit").first()).toBeDisabled();
    await page.goto("/automations");
    await expect(page.getByTestId("auto-create-open")).toBeDisabled();
    await expect(page.getByTestId("auto-role-note")).toContainText("needs this role: Administrator or Editor or Publisher or Platform administrator");
  });

  test("knowledge: own chunk needs an independent reviewer; review note required; ingest posts the document", async ({ page }) => {
    const log = await installM37(page, m37Gets(CTX_EDITOR), (c) => {
      if (c.path.startsWith("knowledge/chunks/")) return { body: { chunk_id: "00000000-0000-4000-8000-000000000001", review_id: "fx-rev-1", decision: "APPROVED" } };
      if (c.path === "knowledge/documents") return { status: 201, body: { brand_id: "fx-brand-a", chunk_ids: ["c1", "c2"], duplicates: 0, approval_state: "PENDING" } };
      return undefined;
    });
    await page.goto("/workspace");
    await page.getByTestId("ws-tab-knowledge").click();
    await expect(page.getByTestId("kb-pending")).toContainText("2");
    const rows = page.getByTestId("kb-chunk-row");
    await expect(rows.nth(1).getByTestId("kb-approve")).toBeDisabled();
    await expect(rows.nth(1).getByTestId("kb-self")).toBeVisible();
    await rows.nth(0).getByTestId("kb-approve").click();
    await page.getByTestId("kb-review-dialog-reason").fill("checked against source");
    await page.getByTestId("kb-review-dialog-submit").click();
    await expect(page.getByTestId("kb-review-done")).toContainText("Approved. New content may rest on it.");
    expect(posts(log.calls, "knowledge/chunks/00000000-0000-4000-8000-000000000001/review")[0].body).toEqual({ brand_id: "fx-brand-a", decision: "APPROVED", note: "checked against source" });
    await page.getByTestId("kb-title").fill("Fixture guide");
    await page.getByTestId("kb-content").fill("This fixture document has more than twenty characters.");
    await page.getByTestId("kb-source").fill("fx-guide.pdf");
    await page.getByTestId("kb-ingest-submit").click();
    await expect(page.getByTestId("kb-ingest-done")).toContainText("Stored in 2 part(s)");
  });

  test("billing: null actual cost is 'not reported', supplier costs hidden unless visible, no price", async ({ page }) => {
    await installM37(page, m37Gets(CTX_EDITOR));
    await page.goto("/workspace");
    await page.getByTestId("ws-tab-billing").click();
    await expect(page.getByTestId("billing-reserved")).toContainText("0.42 credits");
    await expect(page.getByTestId("billing-brand-actual")).toHaveText("not reported");
    await expect(page.getByTestId("billing-automation-actual")).toContainText("0 credits");
    await expect(page.getByTestId("billing-alert")).toHaveAttribute("data-code", "SPEND_80_PCT");
    await expect(page.getByTestId("billing-supplier")).toHaveCount(0);
    await expect(page.getByTestId("billing-supplier-hidden")).toBeVisible();
    await expect(page.getByTestId("billing-prices")).toContainText("Pending owner");
    await expect(page.locator("main")).not.toContainText(/₹|USD|INR/);
  });

  test("billing: a person of chosen brands is told that the limits are not shown to them, never zero", async ({ page }) => {
    await installM37(page, { ...m37Gets(CTX_EDITOR), "clients/fx-client-a/usage": { ...USAGE, limits_withheld: true, credit_allocation_microcredits: null, spend_limit_microcredits: null, alerts: [] } });
    await page.goto("/workspace");
    await page.getByTestId("ws-tab-billing").click();
    await expect(page.getByTestId("billing-allocation")).toContainText("not shown to you");
    await expect(page.getByTestId("billing-limit")).toContainText("not shown to you");
  });

  test("billing: supplier costs shown only when the backend marks them visible; null cost not reported", async ({ page }) => {
    const usage = { ...USAGE, supplier_costs_visible: true, supplier_costs: [{ provider_id: "mock", operation: "text", requests: 4, mock_requests: 4, cost_microcredits: null }] };
    await installM37(page, { ...m37Gets(CTX_EDITOR), "clients/fx-client-a/usage": usage });
    await page.goto("/workspace");
    await page.getByTestId("ws-tab-billing").click();
    await expect(page.getByTestId("billing-supplier-row")).toHaveCount(1);
    await expect(page.getByTestId("billing-supplier-cost")).toHaveText("not reported");
  });
});

test.describe("Automation Studio", () => {
  test("create from template posts and opens the new automation", async ({ page }) => {
    const log = await installM37(page, m37Gets(CTX_EDITOR), (c) => (c.method === "POST" && c.path === "automations" ? { status: 201, body: automation() } : undefined));
    await page.goto("/automations");
    await expect(page.getByTestId("auto-row")).toHaveCount(1);
    await page.getByTestId("auto-create-open").click();
    await expect(page.getByTestId("auto-template")).toContainText("Configured ceiling, not a price");
    await page.getByTestId("auto-template").first().click();
    await page.getByTestId("auto-name").fill("Daily tips");
    await page.getByTestId("auto-create-submit").click();
    await page.waitForURL("**/automations/fx-auto-1");
    expect(posts(log.calls, "automations")[0].body).toEqual({ brand_id: "fx-brand-a", name: "Daily tips", template_id: "whatsapp_educational" });
    await expect(page.getByTestId("auto-detail")).toBeVisible();
  });

  test("detail: author cannot approve own version; SELF_APPROVAL surfaced; activation needs approval", async ({ page }) => {
    await installM37(page, m37Gets(CTX_EDITOR));
    await page.goto("/automations/fx-auto-1");
    const v2 = page.locator('[data-testid="ver-row"][data-version="2"]');
    await expect(v2.getByTestId("ver-approve")).toBeDisabled();
    await expect(v2.getByTestId("ver-self")).toBeVisible();
    await expect(page.getByTestId("auto-active")).toBeDisabled();
    await expect(page.getByTestId("run-manual")).toBeDisabled();
  });

  test("detail: independent approver approves with a note; backend SELF_APPROVAL is explained", async ({ page }) => {
    let n = 0;
    const log = await installM37(page, m37Gets(CTX_APPROVER), (c) => {
      if (c.path === "automations/fx-auto-1/versions/2/approve") {
        n += 1;
        return n === 1 ? err(403, "SELF_APPROVAL", "the author of a version cannot approve it") : { body: automation({ approved_version: 2 }) };
      }
      return undefined;
    });
    await page.goto("/automations/fx-auto-1");
    await page.locator('[data-testid="ver-row"][data-version="2"]').getByTestId("ver-approve").click();
    await page.getByTestId("ver-approve-dialog-reason").fill("reviewed independently");
    await page.getByTestId("ver-approve-dialog-submit").click();
    await expect(page.getByTestId("ver-error")).toHaveAttribute("data-code", "SELF_APPROVAL");
    await expect(page.getByTestId("ver-error")).toContainText("independent human approver");
    expect(posts(log.calls, "automations/fx-auto-1/versions/2/approve")[0].body).toEqual({ note: "reviewed independently" });
  });

  test("runs: Idempotency-Key per intent, failure visualization, cancel needs a reason, retry", async ({ page }) => {
    const gets = { ...m37Gets(CTX_EDITOR), "automations/fx-auto-1": automation({ status: "active", approved_version: 2 }) };
    let runAttempts = 0;
    const log = await installM37(page, gets, (c) => {
      if (c.path === "automations/fx-auto-1/runs") {
        runAttempts += 1;
        return runAttempts === 1 ? err(429, "CONCURRENCY_LIMIT", "the client's concurrent-run limit is reached") : { status: 202, body: run("fx-run-new", "awaiting_approval") };
      }
      if (c.path === "automations/runs/fx-run-queued/cancel") return { body: run("fx-run-queued", "cancelled") };
      if (c.path === "automations/runs/fx-run-failed/retry") return { body: run("fx-run-failed", "queued") };
      return undefined;
    });
    await page.goto("/automations/fx-auto-1");
    const failed = page.locator('[data-testid="run-row"][data-status="failed"]');
    await expect(failed.getByTestId("run-failure")).toHaveAttribute("data-code", "CLIENT_SPEND_LIMIT_EXCEEDED");
    await expect(failed.getByTestId("run-failure")).toContainText("spending limit");
    await page.getByTestId("run-manual").click();
    await expect(page.getByTestId("run-error")).toHaveAttribute("data-code", "CONCURRENCY_LIMIT");
    await page.getByTestId("run-manual").click();
    await expect(page.getByTestId("run-done")).toContainText(/awaiting approval/i);
    const runCalls = posts(log.calls, "automations/fx-auto-1/runs");
    expect(runCalls).toHaveLength(2);
    const k1 = runCalls[0].headers["idempotency-key"];
    expect(k1).toMatch(/^run-manual-/);
    expect(runCalls[1].headers["idempotency-key"]).toBe(k1); // same intent retried → same key
    expect(runCalls[0].body).toEqual({ trigger: "manual" });
    await page.locator('[data-testid="run-row"][data-status="queued"]').getByTestId("run-cancel").click();
    await expect(page.getByTestId("run-cancel-dialog-submit")).toBeDisabled();
    await page.getByTestId("run-cancel-dialog-reason").fill("not needed today");
    await page.getByTestId("run-cancel-dialog-submit").click();
    await expect.poll(() => posts(log.calls, "automations/runs/fx-run-queued/cancel").length).toBe(1);
    expect(posts(log.calls, "automations/runs/fx-run-queued/cancel")[0].body).toEqual({ reason: "not needed today" });
    await failed.getByTestId("run-retry").click();
    await expect.poll(() => posts(log.calls, "automations/runs/fx-run-failed/retry").length).toBe(1);
  });

  test("schedules: weekly needs weekdays and HH:MM; body carries timezone and spec; pause sends version", async ({ page }) => {
    const log = await installM37(page, m37Gets(CTX_EDITOR), (c) => {
      if (c.path === "automations/fx-auto-1/schedules") return { status: 201, body: { schedule_id: "fx-sched-2", automation_id: "fx-auto-1", kind: "weekly", spec: (c.body as { spec: object }).spec, timezone: "Europe/London", status: "active", next_run_at: "2026-12-28T10:00:00.000Z", production_enabled: false, version: 0 } };
      if (c.path === "automations/schedules/fx-sched-1/status") return { body: { schedule_id: "fx-sched-1", automation_id: "fx-auto-1", kind: "daily", spec: {}, timezone: "Asia/Kolkata", status: "paused", next_run_at: null, production_enabled: false, version: 1 } };
      return undefined;
    });
    await page.goto("/automations/fx-auto-1");
    await page.getByTestId("sched-kind").selectOption("weekly");
    await page.getByTestId("sched-day-0").uncheck();
    await expect(page.getByTestId("sched-errors")).toContainText("Weekdays");
    await page.getByTestId("sched-day-2").check();
    await page.getByTestId("sched-times").fill("25:00");
    await expect(page.getByTestId("sched-errors")).toContainText("HH:MM");
    await page.getByTestId("sched-times").fill("10:00, 18:30");
    await page.getByTestId("sched-tz").fill("Europe/London");
    await page.getByTestId("sched-submit").click();
    await expect(page.getByTestId("sched-done")).toContainText("Real publishing stays switched off");
    expect(posts(log.calls, "automations/fx-auto-1/schedules")[0].body).toEqual({ kind: "weekly", spec: { times: ["10:00", "18:30"], weekdays: [2] }, timezone: "Europe/London", missed_policy: "skip" });
    await page.getByTestId("sched-pause").click();
    await expect.poll(() => posts(log.calls, "automations/schedules/fx-sched-1/status").length).toBe(1);
    expect(posts(log.calls, "automations/schedules/fx-sched-1/status")[0].body).toEqual({ status: "paused", expected_version: 0 });
  });
});

test.describe("workflow editor", () => {
  test("palette, incompatible connections refused, mandatory controls undeletable, live validation per node, save", async ({ page }) => {
    let validations = 0;
    const log = await installM37(page, m37Gets(CTX_EDITOR), (c) => {
      if (c.path === "automations/validate") {
        validations += 1;
        const nodes = ((c.body as { definition: { nodes: { id: string }[] } }).definition.nodes ?? []).map((n) => n.id);
        return nodes.some((id) => id.startsWith("research_") && id !== "research_1")
          ? { body: { ...VALID, valid: false, issues: [{ code: "UNREACHABLE_NODE", message: "every non-trigger node needs an input", node: nodes.find((id) => id.startsWith("research_") && id !== "research_1") }] } }
          : { body: VALID };
      }
      if (c.path === "automations/fx-auto-1/versions") return { status: 201, body: automation({ latest_version: 3 }) };
      return undefined;
    });
    await page.goto("/automations/fx-auto-1/editor");
    await expect(page.getByTestId("flow-node")).toHaveCount(7);
    await expect(page.locator(".react-flow__edge")).toHaveCount(6);
    await expect(page.getByTestId("palette-control")).toContainText("Quality assurance");
    await expect(page.getByTestId("palette-add-schedule_trigger")).toBeDisabled(); // one trigger only
    await expect(page.getByTestId("editor-validation")).toHaveAttribute("data-state", "valid");
    await expect(page.getByTestId("editor-ceiling")).toContainText("Limit per run, not a price");
    await expect(page.getByTestId("editor-ceiling")).toContainText("0.002 credits");

    // Mandatory control: delete is blocked in the UI.
    await flowNode(page, "quality_assurance_4").click();
    await expect(page.getByTestId("node-remove")).toBeDisabled();
    await expect(page.getByTestId("node-mandatory-note")).toContainText("mandatory control");

    // Add a research node; connecting it from the approval is refused (accepts), from the trigger is allowed.
    await page.getByTestId("palette-add-research").click();
    await expect(page.getByTestId("editor-validation")).toHaveAttribute("data-state", "invalid");
    const addedId = (await page.getByTestId("node-panel").getAttribute("data-node")) ?? "";
    expect(addedId).toMatch(/^research_/);
    await expect(flowNode(page, addedId).locator(".flow-node-issues")).toHaveText("1");
    await flowNode(page, "human_approval_5").focus();
    await page.keyboard.press("c");
    await flowNode(page, addedId).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("editor-message")).toHaveAttribute("data-tone", "bad");
    await expect(page.getByTestId("editor-message")).toContainText("cannot feed");
    await expect(page.locator(".react-flow__edge")).toHaveCount(6);
    await flowNode(page, "manual_trigger_0").click();
    await page.getByTestId("node-connect-to").selectOption(addedId); // only nodes that accept a trigger are offered
    expect(await page.getByTestId("node-connect-to").locator("option").allTextContents()).not.toContain("Quality assurance (quality_assurance_4)");
    await page.getByTestId("node-connect").click();
    await expect(page.locator(".react-flow__edge")).toHaveCount(7);

    // Strict config fields from config_schema: script generation has provider/max/tone only.
    await flowNode(page, "script_generation_2").click();
    await expect(page.getByTestId("node-panel").locator('[data-testid^="cfg-"]')).toHaveCount(3);
    await page.getByTestId("cfg-max_microcredits").fill("9");
    await expect(page.getByTestId("cfg-error")).toContainText("at most 5000000");
    await page.getByTestId("cfg-max_microcredits").fill("0.003");

    // Keyboard move (layout only).
    const drawn = (posts(log.calls, "automations/validate")[0].body as { definition: { nodes: { id: string; position: { y: number } }[] } }).definition;
    await flowNode(page, "script_generation_2").focus();
    await page.keyboard.press("ArrowDown");

    await page.getByTestId("editor-save").click();
    await expect(page.getByTestId("editor-save-done")).toContainText("draft v3");
    const save = posts(log.calls, "automations/fx-auto-1/versions")[0].body as { expected_latest_version: number; definition: { nodes: { id: string; config: Record<string, unknown>; position: { y: number } }[]; edges: unknown[] } };
    expect(save.expected_latest_version).toBe(2);
    expect(save.definition.nodes.find((n) => n.id === "script_generation_2")?.config).toEqual({ max_microcredits: 3000 });
    expect(save.definition.nodes.find((n) => n.id === "script_generation_2")?.position.y).toBe(drawn.nodes.find((n) => n.id === "script_generation_2")!.position.y + 20);
    expect(save.definition.nodes.some((n) => n.id === addedId)).toBe(true);
    expect(save.definition.edges).toContainEqual({ from: "manual_trigger_0", to: addedId });
    expect(validations).toBeGreaterThan(1);
    expect(posts(log.calls, "automations/validate")[0].body).toMatchObject({ brand_id: "fx-brand-a" });
  });

  test("the save confirmation stays after the editor reloads onto the saved version", async ({ page }) => {
    let latest = 2; // like the backend: the read after a save reports the new version, which remounts the editor
    await installM37(page, m37Gets(CTX_EDITOR), (c) => {
      if (c.path === "automations/validate") return { body: VALID };
      if (c.method === "POST" && c.path === "automations/fx-auto-1/versions") {
        latest = 3;
        return { status: 201, body: automation({ latest_version: latest }) };
      }
      if (c.method === "GET" && c.path === "automations/fx-auto-1") return { body: automation({ latest_version: latest }) };
      return undefined;
    });
    await page.goto("/automations/fx-auto-1/editor");
    await page.getByTestId("set-budget").fill("0.03");
    await page.getByTestId("editor-save").click();
    await expect(page.getByTestId("editor-bar")).toContainText("Editing from v3"); // the reload has happened
    await expect(page.getByTestId("editor-dirty")).toHaveCount(0);
    await expect(page.getByTestId("editor-save-done")).toContainText("draft v3");
    await page.getByTestId("set-budget").fill("0.031"); // a new edit is not saved: the old confirmation goes
    await expect(page.getByTestId("editor-dirty")).toBeVisible();
    await expect(page.getByTestId("editor-save-done")).toHaveCount(0);
  });

  test("a backend MANDATORY_CONTROL_MISSING / VERSION_CONFLICT on save is shown, nothing assumed saved", async ({ page }) => {
    await installM37(page, m37Gets(CTX_EDITOR), (c) => {
      if (c.path === "automations/validate") return { body: VALID };
      if (c.path === "automations/fx-auto-1/versions") return err(409, "VERSION_CONFLICT", "a newer version exists");
      return undefined;
    });
    await page.goto("/automations/fx-auto-1/editor");
    await page.getByTestId("set-budget").fill("0.03");
    await expect(page.getByTestId("editor-dirty")).toBeVisible();
    await page.getByTestId("editor-save").click();
    await expect(page.getByTestId("editor-save-error")).toHaveAttribute("data-code", "VERSION_CONFLICT");
    await expect(page.getByTestId("editor-dirty")).toBeVisible();
  });

  test("validation endpoint failure is an error, not a 'valid' badge", async ({ page }) => {
    await installM37(page, m37Gets(CTX_EDITOR), (c) => (c.path === "automations/validate" ? err(403, "SCOPE_DENIED", "brand is outside the authenticated scope") : undefined));
    await page.goto("/automations/fx-auto-1/editor");
    await expect(page.getByTestId("editor-validation-error")).toHaveAttribute("data-code", "SCOPE_DENIED");
    await expect(page.getByTestId("editor-validation")).toHaveCount(0);
  });
});
