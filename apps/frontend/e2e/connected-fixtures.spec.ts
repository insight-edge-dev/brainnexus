/**
 * Connected Sandbox Mode against a hermetic fixture backend (home lane E, project "connected-fixtures").
 *
 * These tests fail if a connected page renders fabricated values: bundled offline mock records, offline-demo copy,
 * or a policy-looking default (0, OFF, ₹0.00, BLOCKED) where the backend left a field out. No request reaches the live
 * sandbox or any external host, and no page issues a mutating request on load.
 */
import { expect, test, type Page } from "@playwright/test";
import { baseFixtures, collectStrings, installBackend, type Fixtures } from "./fixtures/connected-backend";
import * as mAnalytics from "../src/mock/analytics";
import * as mBudget from "../src/mock/budget";
import * as mCreative from "../src/mock/creative";
import * as mData from "../src/mock/data";
import * as mGuardian from "../src/mock/guardian";
import * as mIntelligence from "../src/mock/intelligence";
import * as mMemory from "../src/mock/memory";
import * as mOperations from "../src/mock/operations";
import * as mProduction from "../src/mock/production";
import * as mProviders from "../src/mock/providers";
import * as mReadiness from "../src/mock/readiness";
import * as mResearch from "../src/mock/research";
import * as mRuns from "../src/mock/runs";
import * as mSession from "../src/mock/session";
import * as mStaging from "../src/mock/staging";
import * as mUsage from "../src/mock/usage";
import * as mWorkflows from "../src/mock/workflows";

const PAGES = [
  "/", "/studio", "/calendar", "/production", "/media", "/platforms", "/workflows", "/runs", "/onboarding", "/pipeline", "/articles",
  "/research", "/recovery", "/continuity", "/lifecycle", "/approvals", "/policy", "/handoffs", "/evidence", "/think-tank", "/prompts",
  "/factory", "/security", "/memory", "/cockpit", "/analytics", "/budget", "/spend", "/usage", "/credits", "/providers", "/readiness",
  "/health", "/session", "/admin",
  // Mission 37 (their endpoints are absent from the base fixtures: each must show an honest error, never mock data)
  "/platform", "/platform/clients", "/platform/budgets", "/platform/plans", "/workspace", "/automations",
  // Mission 38 lane D: new routes and addressable workspace tabs (same rule: an honest error, never mock data)
  "/automations/fx-auto-1/runs/fx-run-1", "/workspace?tab=team", "/workspace?tab=media", "/workspace?tab=notifications",
  "/workspace?tab=audit", "/workspace?tab=analytics",
] as const;

/**
 * Distinctive strings of the offline mock data: record ids (≥ 12 chars, ≥ 3 segments, with a digit) and sentences
 * (≥ 4 words, ≥ 24 chars). If one of them shows up on a connected page, mock data leaked into Connected Sandbox Mode.
 */
/** Mock strings that are also fixed console copy (a label, not a record); each needs a reason. */
const STATIC_COPY = new Set([
  "Website / website builder", // the pending-owner-decision row label, also printed as fixed copy on the dashboard
]);

function mockSentinels(fixtures: Fixtures): string[] {
  const all = collectStrings([mAnalytics, mBudget, mCreative, mData, mGuardian, mIntelligence, mMemory, mOperations, mProduction, mProviders, mReadiness, mResearch, mRuns, mSession, mStaging, mUsage, mWorkflows]);
  const fixtureText = JSON.stringify(fixtures);
  const id = /^[A-Za-z0-9]+(?:[-_.:][A-Za-z0-9]+){2,}$/;
  return [...all].filter((s) => {
    if (fixtureText.includes(s) || STATIC_COPY.has(s)) return false;
    if (/^\d{4}-\d{2}-\d{2}T/.test(s)) return false; // timestamps are re-formatted on screen; not a reliable sentinel
    if (id.test(s) && s.length >= 12 && /\d/.test(s)) return true;
    return s.length >= 24 && s.trim().split(/\s+/).length >= 4;
  });
}

async function settle(page: Page) {
  await page.waitForLoadState("networkidle");
  // Every resource either rendered or reported a state: no page-level loading skeleton remains.
  await expect(page.locator('[data-testid="loading-state"]')).toHaveCount(0, { timeout: 10_000 });
}

test.describe("connected pages never render offline mock data", () => {
  const fixtures = baseFixtures();
  const sentinels = mockSentinels(fixtures);

  test("sentinel set is meaningful", () => {
    expect(sentinels.length).toBeGreaterThan(50);
  });

  // Negative control: the same detector does find mock records on the offline-demo server, so a pass above means
  // something. (The offline server is the main project's webServer on BN_E2E_PORT.)
  // Limitation: short mock values (provider labels, small numbers) are not sentinels; /spend is covered by the field tests below.
  for (const path of ["/", "/approvals", "/production", "/providers"]) {
    test(`detector control: offline ${path} is flagged`, async ({ page }) => {
      const offline = `http://127.0.0.1:${Number(process.env.BN_E2E_PORT ?? 3100)}${path}`;
      await page.goto(offline);
      await expect(page.getByTestId("offline-demo-indicator")).toBeVisible();
      await settle(page);
      if (path === "/production") await page.getByTestId("production-run-toggle").first().click();
      const text = await page.locator("main").innerText();
      expect(sentinels.filter((s) => text.includes(s)).length, `offline ${path} should contain mock strings`).toBeGreaterThan(0);
    });
  }

  for (const path of PAGES) {
    test(`connected ${path}: no mock record, no offline copy, GET only, loopback only`, async ({ page }) => {
      const log = await installBackend(page, fixtures);
      await page.goto(path);
      await expect(page.getByTestId("mode-indicator")).toBeVisible();
      await settle(page);
      await expect(page.getByTestId("offline-demo-indicator")).toHaveCount(0);
      await expect(page.getByTestId("offline-sample-notice")).toHaveCount(0);
      const text = await page.locator("main").innerText();
      expect(text).not.toMatch(/Offline Demo Mode|offline demo|Mock queue|backend-prototype \(mock\)/i);
      const leaked = sentinels.filter((s) => text.includes(s));
      expect(leaked, `mock strings rendered on connected ${path}`).toEqual([]);
      expect(log.requests.filter((r) => !r.startsWith("GET ")), "no mutating request on page load").toEqual([]);
      expect(log.external).toEqual([]);
    });
  }
});

test.describe("absent backend fields are 'not reported', never a policy-looking default", () => {
  test("spend: no cap, no currency, no paid-usage flag", async ({ page }) => {
    const f = baseFixtures();
    const spend = { ...(f.spend as Record<string, unknown>) };
    delete spend.spend_cap_minor;
    delete spend.real_cap_microcredits;
    delete spend.currency;
    const health = { ...(f["system/health"] as Record<string, unknown>) };
    delete health.paid_usage;
    await installBackend(page, { ...f, spend, "system/health": health });
    await page.goto("/spend");
    await expect(page.getByTestId("spend-cap")).toContainText("not reported");
    await expect(page.getByTestId("paid-usage")).toHaveText("not reported");
    await expect(page.getByTestId("real-calls")).toHaveText("NOT REPORTED");
    await expect(page.getByTestId("zero-spend-state")).toContainText("not reported");
    await expect(page.getByTestId("kpi-spend-cap")).toContainText("not reported");
    await expect(page.getByTestId("kpi-remaining")).toContainText("not reported");
    await expect(page.getByTestId("spend-not-zero")).toBeVisible();
    await expect(page.locator("main")).not.toContainText("₹0.00");
    await expect(page.locator("main")).not.toContainText("ALL DENIED");
  });

  test("spend: reported zero caps are shown as reported, with backend paid-usage flag", async ({ page }) => {
    await installBackend(page, baseFixtures());
    await page.goto("/spend");
    await expect(page.getByTestId("paid-usage")).toHaveText("OFF");
    await expect(page.getByTestId("real-calls")).toHaveText("ALL DENIED");
    await expect(page.getByTestId("kpi-spend-cap")).toContainText("₹0.00");
    // the practice ledger's zero is never shown as what was really spent (Mission 45: connected-m45-commercial.spec.ts)
    await expect(page.getByTestId("kpi-real-spend-value")).toHaveText("Not on this page");
    await expect(page.getByTestId("real-figures")).toContainText("only holds practice figures");
  });

  test("health: absent safety flags; watchdog state as reported", async ({ page }) => {
    const f = baseFixtures();
    const health = { ...(f["system/health"] as Record<string, unknown>) };
    for (const k of ["production", "live_publishing", "paid_usage", "spend_cap_minor"]) delete health[k];
    await installBackend(page, { ...f, "system/health": health });
    await page.goto("/health");
    for (const id of ["flag-production", "flag-live-publishing", "flag-paid-usage", "flag-spend-cap"]) await expect(page.getByTestId(id)).toContainText("not reported");
    await expect(page.getByTestId("watchdog")).toHaveAttribute("data-status", "OK");
    await expect(page.getByTestId("watchdog-service")).toHaveCount(1);
    await expect(page.getByTestId("watchdog-incident")).toHaveCount(1);
    await expect(page.getByTestId("watchdog-incident")).toContainText("SEV2");
    await expect(page.getByTestId("watchdog-incident")).toContainText("not acknowledged");
    await expect(page.locator("main").getByRole("button", { name: /seen|acknowledge|restart|unfreeze/i })).toHaveCount(0); // Mission 45: only for a platform administrator
  });

  test("health: a backend without the watchdog endpoint shows it unavailable, not healthy", async ({ page }) => {
    const f = baseFixtures();
    delete f["watchdog/state"];
    await installBackend(page, f);
    await page.goto("/health");
    await expect(page.getByTestId("watchdog-state")).toHaveAttribute("data-state", "UNAVAILABLE");
    await expect(page.getByTestId("watchdog")).toHaveCount(0);
  });

  test("dashboard: KPIs equal the fixture counts; first-page approvals marked", async ({ page }) => {
    await installBackend(page, baseFixtures());
    await page.goto("/");
    await expect(page.getByTestId("kpi-channels")).toContainText("2");
    await expect(page.getByTestId("approvals-waiting")).toContainText("1 wait for a decision (first page only; more exist)");
    await expect(page.getByTestId("brand-list")).toHaveText("Fixture Brand One");
    await expect(page.getByTestId("dashboard-safety-flags")).toContainText("live publishing OFF · paid usage OFF");
    await expect(page.getByTestId("platform-live-whatsapp")).toHaveText("Publishing off");
  });

  test("dashboard: a live channel record is shown as live, not as 'Publishing off'", async ({ page }) => {
    const f = baseFixtures();
    const ch = f.channels as { items: Record<string, unknown>[] };
    ch.items[0] = { ...ch.items[0], live_enabled: true };
    await installBackend(page, f);
    await page.goto("/");
    await expect(page.getByTestId("platform-live-whatsapp")).toContainText("1 live (unexpected)");
  });
});

test.describe("provider readiness and production progress from the API only", () => {
  test("OpenAI checklist from reported fields; HeyGen absent is 'Not registered'", async ({ page }) => {
    await installBackend(page, baseFixtures());
    await page.goto("/providers");
    const openai = page.getByTestId("readiness-openai");
    await expect(openai).toHaveAttribute("data-ready", "false");
    await expect(openai.locator('[data-check="credential"]')).toHaveAttribute("data-pass", "true");
    await expect(openai.locator('[data-check="enabled"]')).toHaveAttribute("data-pass", "false");
    await expect(openai).not.toContainText(/adapter|gateway|circuit|wired/i);
    await expect(openai.locator('[data-check="cap"]')).toHaveAttribute("data-pass", "false");
    await expect(openai.locator('[data-check="real-execution"]')).toHaveAttribute("data-pass", "false");
    await expect(page.getByTestId("readiness-openai-verdict")).toContainText("Not ready (3 blockers)");
    await expect(page.getByTestId("readiness-heygen")).toHaveAttribute("data-registered", "false");
    await expect(page.getByTestId("readiness-heygen-verdict")).toHaveText(/Not registered/);
    await expect(page.getByTestId("readiness-openai-external")).toContainText("PENDING");
  });

  test("production: stage progress drawn from reported status counts", async ({ page }) => {
    await installBackend(page, baseFixtures());
    await page.goto("/production");
    const bar = page.getByTestId("production-progress");
    await expect(bar).toHaveAttribute("data-state", "REPORTED");
    await expect(bar).toHaveAttribute("data-total", "19");
    await expect(bar).toHaveAttribute("data-done", "4");
  });

  test("production: a summary without counts says so", async ({ page }) => {
    const f = baseFixtures();
    const runs = f["production/runs"] as { items: Record<string, unknown>[] };
    runs.items[0] = { ...runs.items[0], counts: {}, status_counts: [] };
    await installBackend(page, f);
    await page.goto("/production");
    await expect(page.getByTestId("production-progress")).toHaveAttribute("data-state", "NOT_REPORTED");
  });
});

test.describe("production run detail: content pipeline fields from the API only", () => {
  const T = "2026-12-21T00:00:00.000Z";
  function detail(extra: Record<string, unknown>) {
    return {
      run_id: "fx-run-0001", run_status: "COMPLETED_WITH_HOLDS", status: "COMPLETED_WITH_HOLDS", pipeline: "whatsapp",
      brand_id: "fx-brand-1", channel_id: "fx-channel-1", property_id: null, topic: "Fixture production topic",
      workflow_id: "W99", requested_by: "fx-user-1", created_at: T, updated_at: T, version: "fx", ai: {},
      invariants: {}, waiting_for: null, stages: [], published: false, synthetic: true, ...extra,
    };
  }

  test("reported pipeline stages, cost bound, package and approval are shown as reported", async ({ page }) => {
    const f = baseFixtures();
    f["production/runs/fx-run-0001"] = detail({
      pipeline_stages: [
        { index: 1, key: "research", name: "Research", status: "PASS", reason: "fx research ok", duration_ms: 12, errors: [], estimated_upper_bound_units: 0, finished_at: T, started_at: T, outputs: [], package_items: [], provider_requests: 0, real_spent_microcredits: 0, source_stages: [1], synthetic: true },
        { index: 2, key: "claim_validation", name: "Claim validation", status: "HELD", reason: "fx claim held", duration_ms: null, errors: [{ code: "FX_CLAIM_HELD", message: "fx needs evidence", recovery: "HUMAN_FIX_NEW_RUN" }], estimated_upper_bound_units: 0, finished_at: null, started_at: T, outputs: [], package_items: [], provider_requests: 0, real_spent_microcredits: 0, source_stages: [5], synthetic: true },
      ],
      cost_estimate: { provider_requests: 3, mock_requests: 3, real_requests: 0, estimated_upper_bound_units: 777, estimated_upper_bound_microcredits: null, real_rate_status: "UNKNOWN", real_spent_microcredits: 0, reserved_units: 777, per_stage: [], synthetic: true },
      package: { content_type: "whatsapp", complete: false, missing: ["disclaimer"], failing: [], items: [] },
      approval: { status: "WAITING", decision: null, approver_kind: null, approval_id: null, asset_hash: null, endpoint: null },
      assets: [],
      errors: [{ code: "FX_CLAIM_HELD", stage_key: "claim_validation" }],
    });
    await installBackend(page, f);
    await page.goto("/production");
    await page.getByTestId("production-run-toggle").first().click();
    const panel = page.getByTestId("production-pipeline");
    await expect(panel.getByTestId("production-pipeline-stage")).toHaveCount(2);
    await expect(panel.getByTestId("production-pipeline-stage-error")).toContainText("FX_CLAIM_HELD: fx needs evidence");
    await expect(page.getByTestId("production-cost")).toContainText("3 request(s) (3 simulated, 0 real)");
    await expect(page.getByTestId("production-cost-microcredits")).toContainText("highest cost not known (Unknown)");
    await expect(page.getByTestId("production-package")).toHaveAttribute("data-complete", "false");
    await expect(page.getByTestId("production-package")).toContainText("missing disclaimer");
    await expect(page.getByTestId("production-assets")).toContainText("none stored");
    await expect(page.getByTestId("production-errors")).toContainText("FX_CLAIM_HELD at claim_validation");
  });

  test("a backend without the pipeline fields reads 'not reported', never a default", async ({ page }) => {
    const f = baseFixtures();
    f["production/runs/fx-run-0001"] = detail({});
    await installBackend(page, f);
    await page.goto("/production");
    await page.getByTestId("production-run-toggle").first().click();
    await expect(page.getByTestId("production-pipeline-empty")).toContainText("not reported");
    for (const id of ["production-cost", "production-package", "production-approval", "production-assets"]) {
      await expect(page.getByTestId(id)).toContainText("not reported");
    }
    await expect(page.getByTestId("production-package")).toHaveAttribute("data-complete", "unknown");
  });
});

test.describe("safety banner: policy values cross-checked against the backend", () => {
  test("backend agrees → CONFIRMED", async ({ page }) => {
    await installBackend(page, baseFixtures());
    await page.goto("/spend");
    await expect(page.getByTestId("safety-backend-check")).toHaveAttribute("data-state", "CONFIRMED");
  });

  test("backend reports paid usage ON → MISMATCH, shown as an alert", async ({ page }) => {
    const f = baseFixtures();
    await installBackend(page, { ...f, "system/health": { ...(f["system/health"] as Record<string, unknown>), paid_usage: true } });
    await page.goto("/spend");
    const pill = page.getByTestId("safety-backend-check");
    await expect(pill).toHaveAttribute("data-state", "MISMATCH");
    await expect(pill).toContainText("paid usage ON");
  });

  test("backend omits flags → PARTIAL, never CONFIRMED", async ({ page }) => {
    const f = baseFixtures();
    const health = { ...(f["system/health"] as Record<string, unknown>) };
    delete health.live_publishing;
    await installBackend(page, { ...f, "system/health": health });
    await page.goto("/spend");
    const pill = page.getByTestId("safety-backend-check");
    await expect(pill).toHaveAttribute("data-state", "PARTIAL");
    await expect(pill).toContainText("live publishing not reported");
  });

  test("backend unreachable → UNVERIFIED", async ({ page }) => {
    const f = baseFixtures();
    delete f["system/health"];
    await installBackend(page, f);
    await page.goto("/providers");
    await expect(page.getByTestId("safety-backend-check")).toHaveAttribute("data-state", "UNVERIFIED");
  });

  test("offline demo → POLICY_ONLY", async ({ page }) => {
    await page.goto(`http://127.0.0.1:${Number(process.env.BN_E2E_PORT ?? 3100)}/spend`);
    await expect(page.getByTestId("safety-backend-check")).toHaveAttribute("data-state", "POLICY_ONLY");
  });
});
