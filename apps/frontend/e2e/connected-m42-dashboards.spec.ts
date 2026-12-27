/**
 * Mission 42: Super Admin and client dashboard fixes against the hermetic fixture backend (project
 * "connected-fixtures"). Fixtures are synthetic; the refusals below repeat the backend's own answers
 * (brand_of() in the *_router.py files, target_tenant() and require_platform_admin() in core/clients.py). None of
 * this is backend evidence.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_ADMIN, CTX_EDITOR, OVERVIEW, PLANS, T, account, automation, client, err, installM37, m37Gets, posts, summary, type Call, type Handler, type Reply } from "./fixtures/m37-backend";
import { CID, ADMIN_CLIENTS, detail, m41Gets, overview, portalMe } from "./fixtures/m41-backend";
import { SIGNOFFS, m39Gets } from "./fixtures/m39-backend";

const NO_BRANDS = { items: [], next_cursor: null, synthetic: true };
const OPERATOR = { ...client(), tenant_id: "platform-operator", name: "platform-operator", display_name: "Fixture Operator", brands: [] };
const BRAND_MSG = "brand_id is required for a multi-brand principal";
const TENANT_MSG = "tenant_id is required for a platform administrator";

/** The routers that read one brand of the principal's own organization. */
const BRAND_PINNED = /^(creative|media|cockpit)\/|^platforms\/(?!connectors$|format-limits$)/;
const pinned = (c: Call): Reply =>
  BRAND_PINNED.test(c.path) && c.method === "GET" && c.path !== "creative/profiles" && !new URLSearchParams(c.search).get("brand_id") ? err(422, "BRAND_REQUIRED", BRAND_MSG) : undefined;

/** A Super Admin as the backend sees one: the operator organization, no brand of its own. */
function adminGets(over: Record<string, unknown> = {}): Record<string, unknown> {
  const clients = { items: [{ ...summary(1), tenant_id: "fx-client-a", display_name: "Fixture Client A" }], total: 1, limit: 100, offset: 0 };
  return { ...m37Gets(CTX_ADMIN), brands: NO_BRANDS, "platform/clients": clients, "clients/platform-operator": OPERATOR, ...over };
}

async function noOutage(page: Page) {
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  await expect(page.locator("main")).not.toContainText(/start the services/i);
}

test.describe("client and brand must be selected", () => {
  for (const path of ["/media", "/platforms", "/cockpit"]) {
    test(`${path}: a Super Admin is asked for a client and a brand, and the workspace then opens on them`, async ({ page }) => {
      await installM37(page, adminGets(), pinned);
      await page.goto(path);
      await expect(page.getByTestId("client-read-choose")).toHaveText(/Choose a client above/);
      await expect(page.getByLabel("Client", { exact: true })).toHaveCount(1); // one chooser
      await noOutage(page);
      await page.getByTestId("client-read-bar-tenant").selectOption("fx-client-a");
      await page.getByTestId("client-read-bar-brand").selectOption("fx-brand-b");
      await expect(page).toHaveURL(new RegExp(`${path}\\?tenant=fx-client-a&brand=fx-brand-b$`));
      await page.goto("/workspace");
      await expect(page.getByTestId("scope-bar-tenant")).toHaveValue("fx-client-a");
      await expect(page.getByTestId("scope-bar-brand")).toHaveValue("fx-brand-b");
    });
  }

  for (const [path, own] of [["/onboarding", /^clients\/platform-operator\//], ["/workspace", /^clients\/platform-operator\/|^accounts/], ["/executions", /^executions/], ["/client-studio", /^client-/], ["/content/corrections", /corrections/]] as const) {
    test(`${path}: one chooser and no request about "nobody" before a client is chosen`, async ({ page }) => {
      const log = await installM37(page, adminGets(), pinned);
      await page.goto(path);
      await expect(page.getByTestId("choose-client")).toContainText("Choose a client above");
      await expect(page.getByRole("combobox", { name: "Client", exact: true })).toHaveCount(1);
      await noOutage(page);
      expect(log.calls.filter((c) => own.test(c.path)).map((c) => c.path)).toEqual([]);
      // the choice goes into the address: a reload keeps it
      await page.getByTestId("scope-bar-tenant").selectOption("fx-client-a");
      await expect(page).toHaveURL(/[?&]tenant=fx-client-a/);
      await expect(page.getByTestId("choose-client")).toHaveCount(0);
      await page.reload();
      await expect(page.getByTestId("scope-bar-tenant")).toHaveValue("fx-client-a");
    });
  }

  for (const [path, area] of [["/quality", "quality"], ["/search-figures", "search"], ["/workspace/niches", "niches"], ["/workspace/strategy", "strategy"], ["/intelligence/knowledge", "knowledge"]]) {
    test(`${path}: asks for the client instead of loading without end or claiming there is no brand`, async ({ page }) => {
      await installM37(page, adminGets(), pinned);
      await page.goto(path);
      await expect(page.getByTestId(`${area}-no-brand`)).toContainText("Choose a client above");
      await expect(page.getByTestId("loading-state")).toHaveCount(0);
      await expect(page.locator("main nav.tabs")).toHaveCount(0); // the tabs of the shell are the only row
    });
  }

  test("/media and /platforms send no brand-scoped request without a brand", async ({ page }) => {
    const log = await installM37(page, adminGets(), pinned);
    for (const path of ["/media", "/platforms"]) {
      await page.goto(path);
      await expect(page.getByTestId("client-read-choose")).toBeVisible();
      await expect(page.getByText("No channels in scope")).toHaveCount(0); // a missing choice is not an empty result
    }
    expect(log.calls.filter((c) => pinned(c)).map((c) => c.path)).toEqual([]);
  });

  test("/cockpit: the administrator reads words, not codes, and the money of the real orders", async ({ page }) => {
    const caps = "A38 platform-analytics capabilities (C062, C079) are not implemented and the spend cap is 0";
    const m = (measure_id: string, value: number | null, breakdown: unknown[] = []) => ({ measure_id, label: `raw ${measure_id}`, definition: "Central Brain executions", unit: "count", value, status: value === null ? "MISSING" : "MEASURED", missing_reason: value === null ? caps : null, source: "db:policy_impacts+policy_versions", last_seen_at: value ? T : null, breakdown, client_visible: true });
    const card = (n: number, over: Record<string, unknown> = {}) => ({ card_id: `card-${n}`, kind: "FAILURE", severity: "BLOCKING", title: "W03 run HELD (POLICY_HOLD)", detail: "no admissible, unexpired candidate signal (nothing to queue)", record: { kind: "execution", id: `fx-run-${n}`, workflow_id: "W03" }, basis: "escalation: execution HELD recorded with failure class POLICY_HOLD", required_human_action: "Resolve the hold reason, then resubmit", console_path: "/workflows", authority: "human_decides", performs_action: false, record_at: T, synthetic: true, ...over });
    const measures = [m("executions_by_workflow_status", 4, [{ workflow_id: "W03", status: "HELD", count: 3 }, { workflow_id: "UNSPECIFIED", status: "CANCELLED", count: 1 }]), m("policy_holds", 0), m("platform_reach", null), m("evidence_gaps", null)];
    const event = (seq: number, over: Record<string, unknown> = {}) => ({ event_ref: `fx:${seq}`, execution_id: "fx-run-1", workflow_id: "W03", kind: "step", to_status: null, step_id: "s1", role_id: "A03", capability_id: "O03", created_at: T, recorded: true, source: "db:brain_execution_events", ...over });
    const snap = {
      brand_id: "fx-brand-a", audience: "founder", window_days: 7, as_of: T, gates: [], measures, exceptions: [], performs_actions: false, published: false, synthetic: true, last_report: null,
      decision_cards: [card(1), card(2), card(3, { kind: "APPROVAL_PENDING", severity: "ATTENTION", title: "Historical backfill SYNTHETIC_ONLY", detail: "Level sandbox_review, risk standard; source synthetic sandbox approval request", record: { kind: "approval", id: "fx-a" }, basis: "versioned approval record (PENDING)", required_human_action: "Review and decide GO or REJECTED" })],
      cards_meta: { dropped_without_record: 0, truncated: 0, order_rule: "fixed rule order: BLOCKING" },
      activity_stream: { stream_status: "VERIFIED", label: "Recorded activity from the execution store", last_seen_at: T, stale_after_s: 86400, items: [event(3, { kind: "transition", to_status: "HELD" }), event(2), event(1)], live_nodes: [], live_telemetry: false, sample: false, synthetic: true, sources: [{ source: "db:brain_executions (W04 results)", readable: true, rows: 0, last_seen_at: null }], stream_sha256: "a".repeat(64) },
      scope: { audience: "founder", brand_id: "fx-brand-a", decision: "ALLOW", allowed_sections: [], denied_sections: [], reasons: [], requester_roles: [], tenant_wide: true, foreign_brand_rows: 0, enforced_by: "server: authenticated principal + forced RLS + explicit brand predicate on every query", browser_only_security: false, scope_sha256: "a".repeat(64) },
      client_view: { as_of: T, window_days: 7, measures: measures.slice(2), excluded: ["policy hold rationale"] }, client_view_status: "PREVIEW_NOT_APPROVED", client_view_approval_id: null,
    };
    const sum = { classes: { measured: { orders: 2, usd_micro: 1_200_000, inr_micropaisa: 0, without_inr: 2 }, estimated: { orders: 1, usd_micro: 300_000, inr_micropaisa: 0, without_inr: 1 } }, examples: false, failed_orders: 0, orders: 3, real_orders: 3, total_inr_micropaisa: null, total_usd_micro: 1_500_000, unclear_orders: 0 };
    const costs = { adjustments: [], start: "2025-12-27", end: "2026-12-27", group: "provider", group_count: 0, groups: [], order_count: null, orders: null, totals: sum, pieces: { delivered: 0, with_real_orders: 0, inr_micropaisa_per_delivered: null } };
    await installM37(page, { ...adminGets(), "portal/me": portalMe("admin"), "platform/commercial/costs": costs, "work-registry": { workflows: [{ id: "W03", name: "Find topics" }], agents: [], abilities: [], tools: [] } }, (c) => (c.path === "cockpit/snapshot" ? { body: snap } : undefined));
    await page.goto("/cockpit?tenant=fx-client-a&brand=fx-brand-a");
    const main = page.getByTestId("cockpit");
    await expect(page.getByTestId("cockpit-card").first()).toContainText("Find topics: on hold · Run · 2 times");
    await expect(page.getByTestId("cockpit-card")).toHaveCount(2);
    await expect(page.getByTestId("measure-platform_reach")).toContainText("Not known");
    await expect(page.getByTestId("cockpit-workflow-row").nth(1)).toContainText("Stopped by a person");
    await expect(page.getByTestId("cockpit-stream-row").nth(1)).toContainText("2 times");
    await expect(page.getByTestId("cockpit-spend")).toContainText("Spent on real AI content");
    await expect(page.getByTestId("cockpit-spend-value")).toContainText("1.5");
    await expect(page.getByTestId("cockpit-spend")).toContainText("3 real orders in 12 months, 1 of them estimated");
    expect(await main.innerText()).not.toMatch(/RLS|db:|spend cap|principal|SYNTHETIC|MISSING|HELD|POLICY_HOLD|\b[AC]\d{2,3}\b|\bW\d{2}\b|sandbox/);
    // every figure has a tile wide enough for it, and no word is torn apart
    const tiles = page.locator('.kpi[data-testid^="measure-"]');
    await expect(tiles.first()).toBeVisible();
    for (const width of [1440, 1280, 840, 390]) {
      await page.setViewportSize({ width, height: 900 });
      const found = await tiles.evaluateAll((l) =>
        l.map((t) => {
          const words = document.createRange();
          words.selectNodeContents(t.querySelector(".kpi-value") as HTMLElement);
          const text = (t.querySelector(".kpi-value") as HTMLElement).innerText.trim().split(/\s+/).length;
          return { text, width: Math.round(t.getBoundingClientRect().width), lines: new Set([...words.getClientRects()].map((r) => Math.round(r.bottom / 8))).size, over: t.scrollWidth - t.clientWidth };
        }),
      );
      if (width > 600) expect(Math.min(...found.map((f) => f.width)), `narrowest tile at ${width}`).toBeGreaterThanOrEqual(160);
      expect(found.filter((f) => f.lines > f.text || f.over > 0), `torn or cut at ${width}`).toEqual([]);
    }
  });

  test("/cockpit: a client administrator with several brands gets the first brand and can switch", async ({ page }) => {
    const brand = (id: string, name: string) => ({ brand_id: id, tenant_id: "fx-client-a", name, voice_summary: null, memory_item_count: 0, synthetic: true });
    const snap = (id: string) => ({
      brand_id: id, audience: "client", window_days: 7, as_of: T, gates: [], measures: [], decision_cards: [], cards_meta: null, activity_stream: null, exceptions: [],
      scope: { decision: "ALLOW", reasons: [], tenant_wide: true, foreign_brand_rows: 0, enforced_by: "backend", browser_only_security: false, scope_sha256: "a".repeat(64) },
      client_view: null, client_view_status: "NONE_APPROVED", client_view_approval_id: null, last_report: null, performs_actions: false, published: false, synthetic: true,
    });
    const log = await installM37(page, { ...m37Gets(CTX_EDITOR), brands: { items: [brand("fx-brand-a", "Fixture Brand A"), brand("fx-brand-b", "Fixture Brand B")], next_cursor: null, synthetic: true } }, (c) => {
      const refused = pinned(c);
      if (refused) return refused;
      return c.path === "cockpit/snapshot" ? { body: snap(new URLSearchParams(c.search).get("brand_id") as string) } : undefined;
    });
    await page.goto("/cockpit");
    await expect(page.getByTestId("cockpit")).toContainText("fx-brand-a");
    await page.getByLabel("Brand", { exact: true }).selectOption("fx-brand-b");
    await expect(page.getByTestId("cockpit")).toContainText("fx-brand-b");
    expect(log.calls.filter((c) => c.path === "cockpit/snapshot").map((c) => new URLSearchParams(c.search).get("brand_id"))).toEqual(["fx-brand-a", "fx-brand-b"]);
    await expect(page.getByTestId("scope-required")).toHaveCount(0);
  });

  const automations: Handler = (c) => {
    if (c.method !== "GET" || !/^automations\/(fx-auto-1|runs\/fx-run-queued)$/.test(c.path)) return undefined;
    const t = new URLSearchParams(c.search).get("tenant_id");
    if (!t) return err(422, "CLIENT_REQUIRED", TENANT_MSG);
    return t === "fx-client-a" ? undefined : err(404, "AUTOMATION_NOT_FOUND", "automation not found");
  };

  test("/automations/[id]: selecting the client loads the automation in place", async ({ page }) => {
    const two = { items: [{ ...summary(1), tenant_id: "fx-client-a" }, { ...summary(2), tenant_id: "fx-client-b", display_name: "Fixture Client B" }], total: 2, limit: 100, offset: 0 };
    const log = await installM37(page, adminGets({ "platform/clients": two, "automations/fx-auto-1": automation(), "clients/fx-client-b": { ...client(), tenant_id: "fx-client-b" } }), automations);
    await page.goto("/automations/fx-auto-1");
    const s = page.getByTestId("scope-required");
    await expect(s).toHaveAttribute("data-missing", "client");
    await expect(s).toContainText("CLIENT_REQUIRED");
    await noOutage(page);
    // the wrong client is "not found", and the selector stays reachable
    await s.getByTestId("scope-required-bar-tenant").selectOption("fx-client-b");
    await expect(page.getByTestId("not-found")).toBeVisible();
    await page.getByTestId("not-found-scope-bar-tenant").selectOption("fx-client-a");
    await expect(page.getByTestId("auto-detail")).toBeVisible();
    expect(log.calls.filter((c) => c.path === "automations/fx-auto-1").map((c) => new URLSearchParams(c.search).get("tenant_id")).slice(-1)).toEqual(["fx-client-a"]);
    // a remembered client is used from the first request on: no refused request while the client list loads
    const before = log.calls.length;
    await page.goto("/automations/fx-auto-1/editor");
    await expect(page.getByTestId("scope-required")).toHaveCount(0);
    await expect.poll(() => log.calls.slice(before).filter((c) => c.path === "automations/fx-auto-1").length).toBeGreaterThan(0);
    expect(log.calls.slice(before).filter((c) => c.path === "automations/fx-auto-1" && !c.search.includes("tenant_id=fx-client-a"))).toEqual([]);
  });

  test("/content/[id] without a client in the link: the chosen client goes into the address", async ({ page }) => {
    await installM37(page, { ...m41Gets("admin"), "clients/platform-operator": OPERATOR, "platform/clients": adminGets()["platform/clients"], [`content/items/${CID}`]: detail() }, (c) =>
      c.path === `content/items/${CID}` && !c.search.includes("tenant_id=") ? err(422, "CLIENT_REQUIRED", TENANT_MSG) : undefined,
    );
    await page.goto(`/content/${CID}`);
    await expect(page.getByTestId("scope-required")).toBeVisible();
    await noOutage(page);
    await page.getByTestId("scope-required-bar-tenant").selectOption("fx-client-a");
    await page.getByTestId("scope-required-use").click();
    await expect(page).toHaveURL(new RegExp(`/content/${CID}\\?tenant=fx-client-a$`));
    await expect(page.getByTestId("content-detail")).toBeVisible();
  });

  test("another 422 is a rejected request with its code; only an unreachable backend says so", async ({ page }) => {
    let reply: Reply = err(422, "VALIDATION_FAILED", "request failed sandbox contract validation");
    await installM37(page, m37Gets(CTX_ADMIN), (c) => (c.path === "platform/overview" ? reply : undefined));
    await page.goto("/platform");
    const r = page.getByTestId("request-rejected");
    await expect(r).toHaveAttribute("data-state", "REJECTED");
    await expect(r).toContainText("VALIDATION_FAILED");
    await expect(page.getByTestId("scope-required")).toHaveCount(0);
    await noOutage(page);
    reply = err(503, "BACKEND_UNREACHABLE", "sandbox backend unreachable");
    await r.getByTestId("request-rejected-retry").click();
    await expect(page.getByTestId("connection-error")).toContainText("start the services");
  });
});

test.describe("a save confirmation survives the reload it causes", () => {
  test("plans: shown after the form closes, cleared when the next edit starts", async ({ page }) => {
    let plans: unknown = PLANS;
    await installM37(page, m37Gets(CTX_ADMIN), (c) => {
      if (c.path !== "platform/plans") return undefined;
      if (c.method !== "PUT") return { body: plans };
      const saved = { ...PLANS.items[0], version: 3, limits: { max_brands: 5, max_accounts: 12 } };
      plans = { items: [saved] };
      return { body: saved };
    });
    await page.goto("/platform/plans");
    await page.getByTestId("plan-edit").click();
    await page.getByTestId("plan-max_accounts").fill("12");
    await page.getByTestId("plan-save").click();
    await expect(page.getByTestId("plan-row")).toContainText("v3");
    await expect(page.getByTestId("plan-form")).toHaveCount(0);
    await expect(page.getByTestId("plan-done")).toContainText("fx-plan-std saved (version 3)");
    await page.getByTestId("plan-edit").click();
    await expect(page.getByTestId("plan-done")).toHaveCount(0);
  });

  test("plans: a refused save keeps the form and its error", async ({ page }) => {
    await installM37(page, m37Gets(CTX_ADMIN), (c) => (c.method === "PUT" ? err(409, "VERSION_CONFLICT", "plan changed") : undefined));
    await page.goto("/platform/plans");
    await page.getByTestId("plan-edit").click();
    await page.getByTestId("plan-save").click();
    await expect(page.getByTestId("plan-error")).toContainText("VERSION_CONFLICT");
    await expect(page.getByTestId("plan-form")).toBeVisible();
    await expect(page.getByTestId("plan-done")).toHaveCount(0);
  });

  test("platform channel configuration", async ({ page }) => {
    const channel = (version: number, name: string) => ({
      channel_id: "fx-ch-yt", configured: true, credential_refs: [], display_name: name, label: "Fixture channel", live_enabled: false, manual_daily_capacity: null, oauth_redirect_uri: null, oauth_scopes: [],
      platform: "youtube", property_id: null, publishing_method: "API_PREPARED_DISABLED", synthetic: true, timezone: "Asia/Kolkata", updated_at: T, updated_by: "fx-editor", version,
    });
    let current = channel(1, "Fixture channel");
    await installM37(page, { ...m37Gets(CTX_EDITOR), brands: { items: [{ brand_id: "fx-brand-a", name: "Fixture Brand A" }], next_cursor: null, synthetic: true } }, (c) => {
      if (c.path === "platforms/channels") return { body: { items: [current] } };
      if (c.method === "PUT" && c.path === "platforms/channels/fx-ch-yt/config") {
        current = channel(2, String((c.body as Record<string, unknown>).display_name));
        return { body: current };
      }
      return undefined;
    });
    await page.goto("/platforms");
    const config = page.getByTestId("platform-config");
    await expect(config).toHaveAttribute("data-version", "1");
    await config.getByLabel("Display name").fill("Renamed channel");
    await config.getByTestId("platform-config-save").click();
    await expect(config).toHaveAttribute("data-version", "2");
    await expect(config.getByText("Saved as version 2.")).toBeVisible();
    await config.getByLabel("Display name").fill("Renamed again");
    await expect(config.getByText("Saved as version 2.")).toHaveCount(0);
  });

  test("workspace account", async ({ page }) => {
    await installM37(page, m37Gets(CTX_EDITOR), (c) => (c.method === "PATCH" && c.path === "accounts/fx-acc-yt" ? { body: { ...account("fx-acc-yt", "youtube", "draft", "ENABLED_PLANNING", 2), display_name: "Renamed account" } } : undefined));
    await page.goto("/workspace?tab=accounts");
    await page.getByTestId("acc-row").filter({ hasText: "fx-acc-yt" }).getByTestId("acc-edit").click();
    await page.getByTestId("acc-edit-name").fill("Renamed account");
    await page.getByTestId("acc-edit-save").click();
    await expect(page.getByTestId("acc-editor")).toHaveCount(0);
    await expect(page.getByTestId("acc-status-done")).toContainText("Renamed account saved (version 2)");
  });

  test("approval content revision (the new content version remounts the sign-off panel)", async ({ page }) => {
    const gets = m39Gets(CTX_EDITOR);
    const approvals = gets.approvals as { items: Record<string, unknown>[] };
    let revised = false;
    await installM37(page, gets, (c) => {
      if (c.method === "POST" && c.path === "approvals/fx-approval-0001/revision") {
        revised = true;
        return { body: { approval_id: "fx-approval-0001", content_version: 3, decision: "PENDING" } };
      }
      if (c.path === "approvals") return { body: { ...approvals, items: approvals.items.map((i, n) => (n === 0 ? { ...i, content_version: revised ? 3 : 2 } : i)) } };
      if (c.path === "approvals/fx-approval-0001/signoffs" && revised) return { body: { ...SIGNOFFS, content_version: 3 } };
      return undefined;
    });
    await page.goto("/approvals");
    await page.getByRole("button", { name: /Details for .*Fixture pending draft/ }).click();
    const so = page.getByTestId("signoffs");
    await so.getByTestId("revision-hash").fill("5".repeat(64));
    await so.getByTestId("revision-open").click();
    await page.getByTestId("revision-dialog-reason").fill("corrected a figure in the script");
    await page.getByTestId("revision-dialog-submit").click();
    await expect(so.getByTestId("signoffs-version")).toContainText("v3");
    await expect(so.getByTestId("revision-done")).toContainText("earlier sign-offs no longer count");
  });

  test("new taxonomy node", async ({ page }) => {
    const node = {
      node_id: "10000000-0000-4000-8000-000000000001", level: "industry", parent_id: null, name: "Garden", slug: "garden", path_label: "Garden", path: ["Garden"], status: "active", effective_status: "active",
      version: 1, keywords: [], description: null, sandbox_seed: false, created_at: T, updated_at: T,
    };
    await installM37(page, { ...m37Gets(CTX_ADMIN), "platform/taxonomy/nodes": { nodes: [], counts: {}, sandbox_seed_nodes: 0, label: "fixture" } }, (c) =>
      c.method === "POST" && c.path === "platform/taxonomy/nodes" ? { status: 201, body: node } : undefined,
    );
    await page.goto("/platform/taxonomy");
    await page.getByTestId("taxonomy-new-industry").click();
    await page.getByTestId("taxonomy-create-name").fill("Garden");
    await page.getByTestId("taxonomy-create-submit").click();
    await expect(page.getByTestId("taxonomy-create")).toHaveCount(0);
    await expect(page.getByTestId("taxonomy-create-done")).toContainText("Created Garden (version 1)");
  });

  test("client limits: the confirmation clears on the next edit", async ({ page }) => {
    await installM37(page, m37Gets(CTX_ADMIN), (c) => (c.method === "PUT" && c.path === "platform/clients/fx-client-a/limits" ? { body: client() } : undefined));
    await page.goto("/platform/clients/fx-client-a");
    await page.getByTestId("limit-max_accounts").fill("40");
    await page.getByTestId("limits-save").click();
    await expect(page.getByTestId("limits-done")).toBeVisible();
    await page.getByTestId("limit-max_accounts").fill("41");
    await expect(page.getByTestId("limits-done")).toHaveCount(0);
  });
});

test.describe("overview pages say what is known", () => {
  test("Super Admin home: the clients' numbers, never the empty ones of its own organization, and the way to the platform", async ({ page }) => {
    await installM37(page, { ...m41Gets("admin"), brands: NO_BRANDS });
    await page.goto("/");
    await expect(page.getByTestId("command-home")).toHaveAttribute("data-view", "owner");
    await expect(page.getByTestId("brand-health-row")).toHaveCount(2);
    await expect(page.getByTestId("kpi-grid")).toHaveCount(0);
    await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Platform Overview" }).click();
    await expect(page).toHaveURL(/\/platform$/);
  });

  test("home: figures that cannot be read do not hide the records by state", async ({ page }) => {
    await installM37(page, m41Gets("admin"), (c) => (c.path === "command-overview" ? err(500, "INTERNAL", "fixture failure") : undefined));
    await page.goto("/");
    await expect(page.getByTestId("command-state")).toContainText("INTERNAL");
    await page.getByTestId("all-states").getByText("All records by state").click();
    await expect(page.getByTestId("content-kpi-items")).toBeVisible();
  });

  test("content overview: a status the backend left out is not reported, never 0", async ({ page }) => {
    const o = overview({ clients: ADMIN_CLIENTS });
    const status_counts = (o.status_counts as { status: string }[]).filter((x) => x.status !== "held" && x.status !== "scheduled");
    await installM37(page, m41Gets("admin", { "content/overview": { ...o, status_counts } }));
    await page.goto("/content");
    await expect(page.getByTestId("content-kpi-attention").locator(".kpi-value")).toHaveText("not reported");
    await expect(page.getByTestId("content-kpi-scheduled").locator(".kpi-value")).toHaveText("not reported");
    await expect(page.getByTestId("content-kpi-approval").locator(".kpi-value")).toHaveText("1");
  });

  test("content overview: counts that leave out older records say so", async ({ page }) => {
    await installM37(page, m41Gets("admin", { "content/overview": overview({ clients: ADMIN_CLIENTS }) }));
    await page.goto("/content");
    await expect(page.getByTestId("content-kpi-items")).toBeVisible();
    await expect(page.getByTestId("content-overview-truncated")).toHaveCount(0);
    await installM37(page, m41Gets("admin", { "content/overview": overview({ clients: ADMIN_CLIENTS, truncated: true }) }));
    await page.reload();
    await expect(page.getByTestId("content-overview-truncated")).toContainText("the totals and counts are too low");
  });

  test("platform overview: onboarding clients counted, next steps linked, unknown real requests not green, partial list said", async ({ page }) => {
    await installM37(page, {
      ...m37Gets(CTX_ADMIN),
      "platform/overview": { ...OVERVIEW, clients: { total: 4, onboarding: 1, active: 2, suspended: 1, archived: 0 }, provider_requests: { mock: 42, cost_microcredits_real: null } },
      "platform/clients": { items: [summary(1), summary(2, "suspended")], total: 4, limit: 10, offset: 0 },
    });
    await page.goto("/platform");
    await expect(page.getByTestId("kpi-clients-total")).toContainText("2 active · 1 onboarding · 1 suspended · 0 archived");
    await expect(page.getByTestId("kpi-failed").getByRole("link")).toHaveAttribute("href", "/platform/clients");
    await expect(page.getByTestId("kpi-approvals").getByRole("link")).toHaveAttribute("href", "/content?status=awaiting_approval");
    await expect(page.getByTestId("kpi-provider")).toContainText("not reported real");
    await expect(page.getByTestId("kpi-provider").locator(".kpi-icon")).not.toHaveClass(/green|red/);
    await expect(page.getByTestId("ov-clients-partial")).toHaveText("Showing 2 of 4 clients.");
  });

  test("onboarding: a failed plan list is said, not shown as 'no plan'", async ({ page }) => {
    let fail = true;
    await installM37(page, m37Gets(CTX_ADMIN), (c) => (c.path === "platform/plans" && fail ? err(500, "INTERNAL", "plans unavailable") : undefined));
    await page.goto("/platform/clients");
    await page.getByTestId("onboard-open").click();
    await page.getByTestId("onboard-tenant-id").fill("fx-new");
    await page.getByTestId("onboard-name").fill("Fixture New");
    await page.getByTestId("onboard-next").click();
    await expect(page.getByTestId("onboard-plans-error")).toContainText("plans unavailable (INTERNAL)");
    fail = false;
    await page.getByRole("button", { name: "Load plans again" }).click();
    await expect(page.getByTestId("onboard-plan").locator("option")).toHaveCount(2);
    await expect(page.getByTestId("onboard-plans-error")).toHaveCount(0);
  });

  test("a client's page opens that client's workspace, not the last one used", async ({ page }) => {
    await installM37(page, adminGets());
    await page.goto("/platform/clients/fx-client-a");
    await page.getByRole("link", { name: "Open the client workspace" }).click();
    await expect(page.getByTestId("scope-bar-tenant")).toHaveValue("fx-client-a");
  });

  test("a link to a workspace tab opens that tab, not Overview", async ({ page }) => {
    await installM37(page, m39Gets(CTX_EDITOR));
    await page.goto("/oauth/youtube/callback");
    await page.getByTestId("yt-cb-back").click();
    await expect(page.getByTestId("ws-tab-connections")).toHaveAttribute("aria-selected", "true");
  });

  test("a brand page without any brand asks for one instead of showing empty results", async ({ page }) => {
    const log = await installM37(page, adminGets({ "brain/executions": { items: [], next_cursor: null, synthetic: true } }), pinned);
    await page.goto("/runs");
    await expect(page.getByTestId("client-read-choose")).toContainText("Choose a client above");
    expect(log.calls.filter((c) => c.path.startsWith("brain/executions"))).toEqual([]);
  });

  test("the organization selector says it is loading, not that there is no membership or brand", async ({ page }) => {
    await installM37(page, m37Gets(CTX_EDITOR));
    let release: () => void = () => undefined;
    const gate = new Promise<void>((r) => (release = r));
    await page.route("**/api/sandbox/clients/fx-client-a", async (route) => {
      await gate;
      await route.fallback();
    });
    await page.goto("/learning");
    await expect(page.getByTestId("learning-scope-brand")).toHaveText("Loading…");
    release();
    await expect(page.getByTestId("learning-scope-brand").locator("option")).toHaveCount(2);
  });
});

test.describe("Super Admin pages without the platform_admin role", () => {
  // platform_viewer is not a role this backend issues; any operator account without platform_admin behaves the same.
  const VIEWER = { ...CTX_ADMIN, actor_id: "fx-platform-viewer", roles: ["platform_viewer"] };
  const PAGES = ["/platform", "/platform/clients", "/platform/clients/fx-client-a", "/platform/plans", "/platform/taxonomy", "/platform/taxonomy/authorizations", "/platform/knowledge"];
  const WRITES =
    "[data-testid=onboard-open], [data-testid^=lifecycle-]:is(button), [data-testid=limits-save], [data-testid=brand-add-submit], [data-testid=profile-save], [data-testid=plan-new], [data-testid=plan-edit], [data-testid=plan-save], [data-testid=taxonomy-new-industry], [data-testid=taxonomy-seed]";

  test("the backend refuses: every page shows the refusal and no enabled write control", async ({ page }) => {
    const log = await installM37(page, m37Gets(VIEWER), (c) => (/^platform\/|^clients\//.test(c.path) ? err(403, "PLATFORM_ADMIN_REQUIRED", "role 'platform_admin' required") : undefined));
    for (const path of PAGES) {
      await page.goto(path);
      await expect(page.getByTestId("access-denied").first(), path).toBeVisible();
      await expect(page.getByTestId("access-denied").first()).toContainText("PLATFORM_ADMIN_REQUIRED");
      await expect(page.locator("main").locator(WRITES).and(page.locator(":enabled")), path).toHaveCount(0);
      await noOutage(page);
    }
    // /platform/readiness reads general readiness routes, not platform administration: nothing there writes at all
    await page.goto("/platform/readiness");
    await expect(page.getByTestId("ir-providers")).toBeVisible();
    await expect(page.locator("main").locator("form, input, select, textarea")).toHaveCount(0);
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  test("even where the pages can be read, every write control is disabled with its reason", async ({ page }) => {
    const log = await installM37(page, m37Gets(VIEWER));
    for (const [path, ids] of [
      ["/platform/clients", ["onboard-open"]],
      ["/platform/clients/fx-client-a", ["lifecycle-suspended", "limits-save", "brand-add-submit", "profile-save"]],
      ["/platform/plans", ["plan-new", "plan-edit"]],
    ] as const) {
      await page.goto(path);
      if (path.endsWith("fx-client-a")) {
        // valid input, so that only the missing role keeps the controls disabled
        await page.getByTestId("limit-max_accounts").fill("40");
        await page.getByTestId("brand-add-id").fill("fx-new-brand");
        await page.getByTestId("brand-add-name").fill("New brand");
        await page.getByTestId("profile-name").fill("Another name");
      }
      await expect(page.getByTestId("role-note").first()).toContainText("needs this role: Platform administrator");
      for (const id of ids) await expect(page.getByTestId(id).first(), `${path} ${id}`).toBeDisabled();
    }
    expect(posts(log.calls, "platform/plans", "PUT")).toEqual([]);
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });
});
