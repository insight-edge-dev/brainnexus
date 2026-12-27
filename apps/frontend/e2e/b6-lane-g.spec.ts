/**
 * Batch 6 lane G offline checks: /continuity (W27), /lifecycle (W28), /budget, /readiness, /media, /session, /memory,
 * /auth/callback, the /api/auth BFF allowlist,
 * the shared absent-endpoint mapping, the Guardian observation parser, and that every new offline fixture is synthetic
 * and wire-valid. No test talks to a backend: every /api/sandbox request is aborted and recorded.
 */
import { expect, test, type Page } from "@playwright/test";
import { validateWire } from "../src/contracts/validate";
import { parseObservations } from "../src/lib/guardian-client";
import { absentReason } from "../src/lib/optional";
import { SandboxApiError } from "../src/lib/sandbox-client";
import * as BUDGET from "../src/mock/budget";
import * as GUARDIAN from "../src/mock/guardian";
import * as READINESS from "../src/mock/readiness";
import * as SESSION from "../src/mock/session";
import * as MEMORY from "../src/mock/memory";
import * as INTELLIGENCE from "../src/mock/intelligence";
import { memoryTrust, searchErrors } from "../src/lib/memory-client";
import { safeIdpUrl } from "../src/lib/auth-client";
import { isSha256, publishLabel, storeGet } from "../src/lib/creative-client";
import * as CREATIVE from "../src/mock/creative";

async function noBackend(page: Page): Promise<string[]> {
  const calls: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    calls.push(route.request().url());
    return route.abort();
  });
  return calls;
}

/** Labels a control must never carry on these pages (no approval/gate bypass, no enable/charge, no token entry). */
const FORBIDDEN = /approve|reject|acknowledge|reset|restore|recharge|renew|apply|publish|activate|enable|disable|charge|top.?up|purchase|buy|raise|sign.?in as|impersonat|token|bypass|\bgo\b/i;

async function noForbiddenControls(page: Page) {
  await expect(page.locator("main").getByRole("button", { name: FORBIDDEN })).toHaveCount(0);
  await expect(page.locator("main").getByRole("link", { name: FORBIDDEN })).toHaveCount(0);
  await expect(page.locator('main input[type="password"]')).toHaveCount(0);
}

test.describe("guardian consoles offline", () => {
  test("/continuity: W27 run HELD with P0, backend summary, no effects, submit disabled, no backend call", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/continuity");
    await expect(page.locator("h1")).toHaveText("Business Continuity");
    await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
    const run = page.getByTestId("guardian-run");
    await expect(run).toHaveCount(1);
    await expect(run).toHaveAttribute("data-status", "HELD");
    await expect(run.getByTestId("guardian-detail")).toHaveAttribute("data-guardian-status", "P0_OPEN");
    await expect(run.getByTestId("guardian-p0")).toContainText("P0 open (3)");
    await expect(run.getByTestId("run-stop-reason")).toContainText("P0 unverified");
    await expect(run.getByTestId("approval-link")).toHaveAttribute("data-state", "none");
    for (const f of await run.getByTestId("guardian-effect").all()) await expect(f).toHaveAttribute("data-value", "false");
    await expect(run.getByTestId("guardian-section")).toHaveCount(5);
    for (const s of await run.getByTestId("guardian-section").locator("summary").all()) await s.click();
    await expect(run.getByTestId("guardian-report")).not.toContainText(/[{}[\]]|_/); // words, not the raw record
    await expect(run.getByTestId("guardian-summary")).toContainText("nothing is retried, restored, recharged or published");
    await expect(page.getByTestId("guardian-submit")).toBeDisabled();
    await expect(page.getByTestId("guardian-observations")).toBeDisabled();
    await noForbiddenControls(page);
    expect(calls).toEqual([]);
  });

  test("/lifecycle: one run pending an independent human, one HELD for no observations", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/lifecycle");
    await expect(page.locator("h1")).toHaveText("Asset & Provider Lifecycle");
    await expect(page.getByTestId("guardian-console")).toHaveAttribute("data-workflow", "W28");
    const pending = page.locator('[data-testid="guardian-run"][data-status="AWAITING_APPROVAL"]');
    await expect(pending).toHaveCount(1);
    await expect(pending.getByTestId("approval-link")).toHaveAttribute("data-state", "PENDING");
    await expect(pending.getByTestId("approval-link")).toContainText("This page cannot approve");
    await expect(pending.getByTestId("guardian-section")).toHaveCount(4);
    const held = page.locator('[data-testid="guardian-run"][data-status="HELD"]');
    await expect(held.getByTestId("run-stop-reason")).toContainText("nothing to evidence");
    await expect(held.getByTestId("guardian-summary")).toContainText("No summary was produced");
    await expect(held.getByTestId("guardian-report")).toHaveCount(0);
    await expect(page.getByTestId("guardian-form")).toHaveAttribute("data-workflow", "W28");
    await expect(page.getByTestId("guardian-submit")).toBeDisabled();
    await noForbiddenControls(page);
    expect(calls).toEqual([]);
  });

  test("observation parser: only this workflow's arrays of objects within the contract limits", () => {
    expect(parseObservations("W27", "")).toEqual({ ok: true, value: {} });
    expect(parseObservations("W27", '{"provider_events": [{"kind": "x"}]}')).toEqual({ ok: true, value: { provider_events: [{ kind: "x" }] } });
    const bad = (wf: "W27" | "W28", raw: string) => {
      const r = parseObservations(wf, raw);
      return r.ok ? "" : r.errors.join(" | ");
    };
    expect(bad("W27", "{not json")).toContain("not readable");
    expect(bad("W27", "[]")).toContain("not in the expected form");
    expect(bad("W27", '{"assets": []}')).toContain('unknown key "assets"');
    expect(bad("W28", '{"assets": [1]}')).toContain("array of objects");
    expect(bad("W27", JSON.stringify({ billing: Array.from({ length: 11 }, () => ({})) }))).toContain("at most 10");
    expect(bad("W28", '{"brand_id": "b"}')).toContain("unknown key");
  });
});

test.describe("budget, readiness, media, session, memory offline", () => {
  test("/budget: real execution DISABLED, real cap and real spend shown as 0, synthetic credits labelled", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/budget");
    await expect(page.locator("h1")).toHaveText("Budget & Usage");
    await expect(page.getByTestId("budget-real-execution")).toHaveAttribute("data-state", "DISABLED");
    for (const id of ["budget-real-cap", "budget-usage-cap", "budget-real-spend"]) {
      await expect(page.getByTestId(id)).toHaveAttribute("data-state", "ZERO");
      await expect(page.getByTestId(id)).toHaveText("0 µcr");
    }
    await expect(page.getByTestId("budget-denied")).toHaveText("0");
    const syn = page.getByTestId("budget-synthetic");
    await expect(syn.getByTestId("synthetic-label")).toBeVisible();
    await expect(syn).toContainText("It is not money and proves nothing about real costs");
    await expect(page.getByTestId("budget-wallet-granted")).toHaveAttribute("data-value", String(1_000_000));
    await expect(page.getByTestId("budget-wallet-billed")).toHaveText("Unknown");
    await noForbiddenControls(page);
    expect(calls).toEqual([]);
  });

  test("/readiness: rule-based routing, executable vs blocked with reason, missing per-workflow API named", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/readiness");
    await expect(page.locator("h1")).toHaveText("AI Execution & Readiness");
    await expect(page.getByTestId("ai-real-execution")).toHaveAttribute("data-state", "DISABLED");
    await expect(page.getByTestId("ai-routing")).toHaveText("deterministic_rules_v1");
    await expect(page.getByTestId("ai-llm-reasoning")).toHaveText("No (rule based)");
    await expect(page.locator('[data-testid="agent-row"][data-executable="true"]')).toHaveCount(2);
    const blocked = page.locator('[data-testid="agent-row"][data-executable="false"]');
    await expect(blocked).toHaveCount(2);
    for (const b of await blocked.all()) await expect(b.getByTestId("agent-reason")).not.toHaveText("Executable");
    await expect(page.locator('[data-testid="agent-row"][data-role="A41"]').getByTestId("agent-missing")).toHaveText("C045");
    await expect(page.locator('[data-testid="brain-execution"][data-status="HELD"]').getByTestId("execution-reason")).toContainText("No observations");
    const tasks = page.getByTestId("brain-task");
    await expect(tasks).toHaveCount(2);
    for (const t of await tasks.all()) {
      await expect(t).toHaveAttribute("data-live-validated", "false");
      await expect(t.getByTestId("task-live")).toHaveText("No");
      await expect(t.getByTestId("task-blockers")).toContainText("no real provider call has been made");
    }
    await expect(page.getByTestId("tasks-live-validated")).toHaveAttribute("data-value", "0");
    await expect(page.getByTestId("tasks-real-calls")).toHaveText("0");
    await expect(page.locator('[data-testid="brain-task"][data-model-ready="false"]')).toHaveCount(1);
    await expect(page.getByTestId("workflow-status-unavailable").getByTestId("api-unavailable-contract")).toContainText("/sandbox/v1/brain/workflows");
    await noForbiddenControls(page);
    expect(calls).toEqual([]);
  });

  test("/media: library from /creative/assets, header-only detail, PROPOSED profiles, rights BLOCKED, tools disabled offline", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/media");
    await expect(page.locator("h1")).toHaveText("Media Tools");
    await expect(page.getByTestId("media-library-state")).toHaveAttribute("data-state", "OK");
    await expect(page.getByTestId("media-asset")).toHaveCount(1);
    await expect(page.getByTestId("media-render-scope")).toContainText("does not play it");
    await page.getByTestId("media-asset-toggle").click();
    const d = page.getByTestId("asset-detail");
    await expect(d.getByTestId("asset-inspection")).toContainText("not decoded or played");
    await expect(d.getByTestId("asset-publish")).toHaveAttribute("data-state", "BLOCKED");
    await expect(d.getByTestId("asset-report")).toContainText("a PASS approves nothing");
    await expect(d.getByTestId("asset-validate")).toBeDisabled();
    const prof = page.getByTestId("creative-profiles");
    await expect(prof).toHaveAttribute("data-approved-count", "0");
    await expect(prof).toContainText("not approvals");
    for (const p of await page.getByTestId("creative-profile").all()) await expect(p).toHaveAttribute("data-status", "PROPOSED");
    await expect(page.getByTestId("subtitle-submit")).toBeDisabled();
    await expect(page.getByTestId("subtitle-text")).toBeDisabled();
    await expect(page.getByTestId("rights-submit")).toBeDisabled();
    await expect(page.locator("main img, main video, main audio")).toHaveCount(0);
    await expect(page.locator('main input[type="file"]')).toHaveCount(0);
    await noForbiddenControls(page);
    expect(calls).toEqual([]);
  });

  test("creative: 503 store-not-configured and plain 404 map to honest states; rights label never clears UNKNOWN", async () => {
    const respond = (status: number, body: unknown) => (async () => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })) as unknown as typeof fetch;
    expect(await storeGet("creative/assets?brand_id=b", "creative asset list", respond(503, { error_code: "MEDIA_STORE_NOT_CONFIGURED", message: "BN_MEDIA_STORE_DIR is not set", retryable: false }))).toEqual({
      state: "STORE_NOT_CONFIGURED",
      message: "BN_MEDIA_STORE_DIR is not set",
    });
    expect((await storeGet("creative/assets", "creative asset list", respond(404, { detail: "Not Found" }))).state).toBe("UNAVAILABLE");
    await expect(storeGet("creative/assets", "x", respond(403, { error_code: "FORBIDDEN", message: "client refused" }))).rejects.toThrow("client refused");
    await expect(storeGet("creative/assets", "x", respond(503, { error_code: "BACKEND_UNAVAILABLE", message: "down" }))).rejects.toThrow("down");
    for (const s of ["UNKNOWN", "PENDING", "EXPIRED", "RESTRICTED", "SYNTHETIC", null, undefined]) expect(publishLabel(s).state).toBe("BLOCKED");
    expect(publishLabel("CLEARED").state).toBe("CHECK_REQUIRED");
    expect(isSha256("a".repeat(64))).toBe(true);
    expect(isSha256("A".repeat(64))).toBe(false);
    expect(isSha256("../etc")).toBe(false);
  });

  test("/session: principal, IdP PENDING with honest text, signed out, sign-in/out disabled, no token entry", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/session");
    await expect(page.locator("h1")).toHaveText("My account");
    await expect(page.getByTestId("session-actor")).toHaveText("sample-operator");
    await expect(page.getByTestId("session-roles")).toHaveText("Editor");
    await expect(page.getByTestId("session-scope")).toHaveCount(1);
    await expect(page.getByTestId("auth-status")).toHaveAttribute("data-oidc", "PENDING");
    await expect(page.getByTestId("session-idp")).toHaveAttribute("data-state", "PENDING");
    await expect(page.getByTestId("auth-pending-text")).toHaveText("Sign-in unavailable: identity provider decision pending.");
    await expect(page.getByTestId("auth-login-available")).toHaveText("No");
    await expect(page.getByTestId("auth-session")).toHaveAttribute("data-state", "SIGNED_OUT");
    await expect(page.getByTestId("auth-build-note")).toContainText("not possible until a sign-in service is set up");
    await expect(page.getByTestId("auth-sign-in")).toBeDisabled();
    await expect(page.getByTestId("auth-sign-out")).toBeDisabled();
    await expect(page.locator("main input, main textarea, main select")).toHaveCount(0);
    await expect(page.locator("main button:enabled")).toHaveCount(0);
    await noForbiddenControls(page);
    expect(calls).toEqual([]);
  });

  test("/auth/callback offline: nothing is exchanged, code/state never needed", async ({ page }) => {
    const calls: string[] = [];
    await page.route("**/api/**", (route) => {
      calls.push(route.request().url());
      return route.abort();
    });
    await page.goto("/auth/callback?code=sample&state=sample");
    await expect(page.getByTestId("auth-callback")).toHaveAttribute("data-state", "OFFLINE");
    expect(calls).toEqual([]);
  });

  test("/memory: brand summary, ranked results with provenance, model output UNVERIFIED, sections, embeddings DISABLED", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/memory");
    await expect(page.locator("h1")).toHaveText("Brand Memory");
    await expect(page.getByTestId("memory-brand")).toHaveCount(1);
    await expect(page.getByTestId("memory-count")).toHaveText("0");
    await expect(page.getByTestId("memory-real-embeddings")).toHaveAttribute("data-state", "DISABLED");
    const results = page.getByTestId("memory-result");
    await expect(results).toHaveCount(2);
    const model = page.locator('[data-testid="memory-trust"][data-model-origin="true"]');
    await expect(model).toHaveAttribute("data-verification", "UNVERIFIED");
    await expect(model).toHaveAttribute("data-financial-verified", "false");
    await expect(model).toContainText("Not verified financial knowledge");
    await expect(page.getByText("Verified financial knowledge", { exact: true })).toHaveCount(0);
    await expect(page.getByTestId("memory-provenance").first()).toContainText("sample:brand-guide");
    for (const t of ["memory-learning-table", "memory-feedback-table", "memory-proposals-table", "memory-jobs-table"]) {
      await expect(page.getByTestId(`${t}-row`)).toHaveCount(1);
    }
    await expect(page.getByTestId("memory-proposals-table")).toContainText("No"); // auto-apply
    await expect(page.getByTestId("memory-search-submit")).toBeDisabled();
    await expect(page.getByTestId("memory-q")).toBeDisabled();
    await noForbiddenControls(page);
    expect(calls).toEqual([]);
  });

  test("memory trust rule and search validation", () => {
    const base = MEMORY.MOCK_MEMORY_SEARCH.items[1];
    // Even if a backend row claimed VERIFIED + verified_financial_knowledge for model output, the UI does not show it.
    const forged = { ...base, verification: "VERIFIED" as const, verified_financial_knowledge: true, provenance: { ...base.provenance, approval_state: "APPROVED" } };
    expect(memoryTrust(forged)).toEqual({ verification: "VERIFIED", financialVerified: false, modelOrigin: true });
    expect(memoryTrust({ ...forged, provenance: { ...forged.provenance, approval_state: "PENDING" } }).verification).toBe("UNVERIFIED");
    const human = { ...forged, provenance: { ...forged.provenance, origin: "human" } };
    expect(memoryTrust(human).financialVerified).toBe(true);
    expect(memoryTrust({ ...human, verification: "UNVERIFIED" as const }).financialVerified).toBe(false);
    expect(searchErrors({ q: "", k: 5, domain: "", verified_only: false }).join()).toContain("required");
    expect(searchErrors({ q: "x", k: 51, domain: "", verified_only: false }).join()).toContain("1 to 50");
    expect(searchErrors({ q: "x".repeat(501), k: 5, domain: "", verified_only: false }).join()).toContain("500");
    expect(searchErrors({ q: "voice", k: 5, domain: "brand", verified_only: true })).toEqual([]);
  });

  test("auth: only https IdP URLs are navigated; the auth BFF forwards only its five endpoints", async ({ request }) => {
    expect(safeIdpUrl("https://idp.example/authorize?x=1")).toBe("https://idp.example/authorize?x=1");
    for (const bad of ["http://idp.example/a", "javascript:alert(1)", "data:text/html,x", "", null, "not a url"]) expect(safeIdpUrl(bad)).toBeNull();
    // These are refused by the BFF itself, before any backend request.
    const unknown = await request.get("/api/auth/token");
    expect(unknown.status()).toBe(404);
    expect((await unknown.json()).error_code).toBe("NOT_FOUND");
    expect((await request.get("/api/auth/status/extra")).status()).toBe(404);
    expect((await request.post("/api/auth/status", { data: {} })).status()).toBe(405);
    expect((await request.get("/api/auth/login")).status()).toBe(405);
  });

  test("nav: new consoles are linked; Brand Memory is no longer a planned placeholder", async ({ page }) => {
    await page.goto("/");
    const nav = page.getByRole("navigation", { name: "Primary" });
    for (const href of ["/continuity", "/lifecycle", "/budget", "/readiness", "/media", "/session", "/memory"]) {
      await expect(nav.locator(`a[href="${href}"]`)).toHaveCount(1);
    }
  });
});

test.describe("shared states and fixtures", () => {
  test("absentReason: only a route-level 404/405 means 'endpoint absent'; domain errors stay errors", () => {
    expect(absentReason(new SandboxApiError("Not Found", 404, "HTTP_404", null, false), "media list")).toContain("does not offer it: media list (code 404)");
    expect(absentReason(new SandboxApiError("x", 405, "HTTP_405", null, false), "media list")).toContain("code 405");
    expect(absentReason(new SandboxApiError("brand not found", 404, "NOT_FOUND", "c", false), "media list")).toBeNull();
    expect(absentReason(new SandboxApiError("down", 503, "BACKEND_UNAVAILABLE", null, true), "media list")).toBeNull();
    expect(absentReason(new Error("x"), "media list")).toBeNull();
  });

  test("offline mode renders the bundled sample through the shared gate, never a connection error", async ({ page }) => {
    await noBackend(page);
    for (const path of ["/continuity", "/budget", "/readiness", "/session", "/memory", "/media"]) {
      await page.goto(path);
      await expect(page.getByTestId("connection-error")).toHaveCount(0);
      await expect(page.getByTestId("loading-state")).toHaveCount(0);
    }
  });

  test("every new offline fixture is synthetic and wire-valid", () => {
    const modules = { BUDGET, GUARDIAN, READINESS, SESSION, MEMORY, INTELLIGENCE, CREATIVE };
    const bad: string[] = [];
    const walk = (v: unknown, path: string) => {
      if (Array.isArray(v)) return v.forEach((x, i) => walk(x, `${path}[${i}]`));
      if (!v || typeof v !== "object") return;
      for (const [k, x] of Object.entries(v as Record<string, unknown>)) {
        if (k === "synthetic" && x !== true) bad.push(`${path}.${k}=${String(x)}`);
        walk(x, `${path}.${k}`);
      }
    };
    let n = 0;
    for (const [mod, exports] of Object.entries(modules)) {
      for (const [name, value] of Object.entries(exports as Record<string, unknown>)) {
        if (typeof value !== "object" || value === null) continue;
        n++;
        walk(value, `${mod}.${name}`);
        expect((value as { synthetic?: unknown }).synthetic, `${mod}.${name}`).toBe(true);
        expect(validateWire(value), `${mod}.${name}`).toEqual({ ok: true });
      }
    }
    expect(n).toBe(16);
    expect(bad).toEqual([]);
    // Real providers carry a zero cap and zero real spend; nothing in the guardian samples claims an effect.
    for (const p of BUDGET.MOCK_SPEND.providers.filter((x) => x.kind === "real")) {
      expect(p.cap_microcredits).toBe(0);
      expect(p.consumed_microcredits).toBe(0);
    }
    for (const r of [...GUARDIAN.MOCK_CONTINUITY_RUNS.items, ...GUARDIAN.MOCK_LIFECYCLE_RUNS.items]) {
      expect([r.probed, r.restored, r.recharged, r.applied, r.published]).toEqual([false, false, false, false, false]);
    }
    expect(INTELLIGENCE.MOCK_BRAIN_TASKS.items.every((t) => t.live_validated === false)).toBe(true);
    expect(SESSION.MOCK_AUTH_STATUS.login_available).toBe(false);
    expect(CREATIVE.MOCK_CREATIVE_PROFILES.approved_count).toBe(0);
    expect(CREATIVE.MOCK_CREATIVE_PROFILES.items.every((p) => p.status === "PROPOSED" && p.approved_by === null)).toBe(true);
    for (const a of CREATIVE.MOCK_CREATIVE_ASSETS.items) expect(publishLabel(a.provenance.license_status).state).toBe("BLOCKED");
    for (const l of [MEMORY.MOCK_MEMORY_SEARCH, MEMORY.MOCK_MEMORY_FEEDBACK, MEMORY.MOCK_MEMORY_JOBS]) expect(l.real_embeddings).toBe("DISABLED");
    for (const i of MEMORY.MOCK_MEMORY_SEARCH.items) if (i.provenance.origin === "model") expect(memoryTrust(i).verification).toBe("UNVERIFIED");
  });
});
