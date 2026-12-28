/**
 * Batch 9 lane 5 offline checks: generated admin types (compile-time), the shared loopback-aware IdP URL rule, dev
 * principal selection (labels only, never tokens, server-validated), /media carousel/voiceover/lifecycle controls,
 * staging readiness on /providers, and /production (disabled with its reason offline). No test talks to a backend:
 * every /api/sandbox and /api/auth request is aborted.
 */
import { expect, test, type Page } from "@playwright/test";
import { validateWire } from "../src/contracts/validate";
import { adminIdpUrl } from "../src/lib/admin-client";
import { safeIdpUrl } from "../src/lib/auth-client";
import { assetPreviewUrl, findStepOutput, previewKind, scriptSegments } from "../src/lib/creative-client";
import { configuredPrincipals, isValidLabel, tokenFor } from "../src/lib/dev-principal";
import { NAV_GROUPS } from "../src/lib/nav";
import { STAGING_CODE_TEXT } from "../src/lib/staging-client";
import { opaqueFor } from "../src/lib/sandbox-client";
import { productionApi, provenanceKind, provenanceText, readAi, readMedia, readWaiting } from "../src/lib/production-client";
import { MOCK_PRODUCTION_RUN, MOCK_PRODUCTION_RUNS } from "../src/mock/production";
import { MOCK_STAGING_READINESS, MOCK_STAGING_REPORTS, MOCK_STAGING_USAGE } from "../src/mock/staging";

async function noBackend(page: Page): Promise<string[]> {
  const calls: string[] = [];
  for (const glob of ["**/api/sandbox/**", "**/api/auth/**"]) {
    await page.route(glob, (route) => {
      calls.push(route.request().url());
      return route.abort();
    });
  }
  return calls;
}

const SHA = "a".repeat(64);
const FORBIDDEN = /approve|authori[sz]e|enable|activate|charge|purchase|publish now|run evaluation|shutdown|resume|go live/i;

test.describe("B9-5 helpers", () => {
  test("IdP URL: https anywhere; http only loopback->loopback; never javascript:/data:/remote http", () => {
    expect(safeIdpUrl("https://idp.example/authorize", "http://127.0.0.1:3100/session")).toBe("https://idp.example/authorize");
    expect(safeIdpUrl("http://127.0.0.1:8189/authorize?x=1", "http://127.0.0.1:3100/session")).toBe("http://127.0.0.1:8189/authorize?x=1");
    expect(safeIdpUrl("http://localhost:8189/a", "http://localhost:3100/")).toBe("http://localhost:8189/a");
    expect(safeIdpUrl("http://127.0.0.1:8189/a", "https://console.example/")).toBeNull();
    expect(safeIdpUrl("http://idp.example/a", "http://127.0.0.1:3100/")).toBeNull();
    expect(safeIdpUrl("http://127.0.0.1:8189/a", "")).toBeNull();
    for (const bad of ["javascript:alert(1)", "data:text/html,x", "", null, "not a url"]) expect(safeIdpUrl(bad, "http://127.0.0.1:3100/")).toBeNull();
    expect(adminIdpUrl("http://127.0.0.1:8189/a", "http://127.0.0.1:3100/admin")).toBe("http://127.0.0.1:8189/a");
    expect(adminIdpUrl("http://127.0.0.1:8189/a", "http://192.168.1.2:3100/admin")).toBeNull();
  });

  test("dev principals: labels map to server-only tokens; unknown or malformed labels fall back to the default", () => {
    // Mission 38 (K-S1): dev principals need an explicit dev mode (unset BN_ENV fails closed; m38-auth-hardening.spec.ts).
    const env = { BN_ENV: "dev", BN_SANDBOX_API_TOKEN: "t-default-0123456789", BN_SANDBOX_API_PRINCIPALS: JSON.stringify({ "demo-brand": "t-demo-0123456789abc", "Bad Label": "t-x-0123456789abcdef", short: "x", default: "t-override-0123456789" }) };
    expect([...configuredPrincipals(env).keys()]).toEqual(["default", "demo-brand"]);
    expect(tokenFor("demo-brand", env)).toEqual({ label: "demo-brand", token: "t-demo-0123456789abc" });
    expect(tokenFor("nope", env)?.label).toBe("default");
    expect(tokenFor("Bad Label", env)?.label).toBe("default");
    expect(tokenFor(undefined, env)?.token).toBe("t-default-0123456789");
    expect(isValidLabel("demo-brand", env)).toBe(true);
    expect(isValidLabel("short", env)).toBe(false);
    expect(tokenFor("demo-brand", { BN_ENV: "dev", BN_SANDBOX_API_PRINCIPALS: "{not json" })).toBeNull();
    expect([...configuredPrincipals({ BN_ENV: "dev", BN_SANDBOX_API_PRINCIPALS: "[1,2]" }).keys()]).toEqual([]);
  });

  test("media helpers: preview URL, WAV preview kind, W10 design lookup, script segments", () => {
    expect(assetPreviewUrl("brand-synthetic-a", SHA)).toBe(`/api/sandbox/creative/assets/${SHA}/preview?brand_id=brand-synthetic-a`);
    expect(assetPreviewUrl("brand-synthetic-a", "nothex")).toBeNull();
    expect(assetPreviewUrl("", SHA)).toBeNull();
    expect(previewKind("audio/wav", "audio/wav")).toBe("audio");
    expect(previewKind("audio/wav", "video/mp4")).toBeNull();
    expect(previewKind("image/svg+xml", "image/svg+xml")).toBeNull();
    expect(previewKind("text/vtt", "text/vtt")).toBeNull();
    const design = { design_sha256: SHA, layouts: [], assets: [], versions: [] };
    expect(findStepOutput([{ output: { other: 1 } }, { output: { design } }], "design")).toEqual(design);
    expect(findStepOutput([{ output: { storyboard_sha256: SHA, shots: [] } }], "design")).toBeNull();
    expect(scriptSegments(" one \n\n two\r\n")).toEqual([{ text: "one" }, { text: "two" }]);
    expect(scriptSegments("x\n".repeat(60))).toHaveLength(40);
  });

  test("staging fixtures pass the wire contract, carry no model/price/credential and show nothing ready", () => {
    for (const f of [MOCK_STAGING_READINESS, MOCK_STAGING_USAGE, MOCK_STAGING_REPORTS]) expect(validateWire(f).ok).toBe(true);
    expect(MOCK_STAGING_READINESS.ready_for_real_run).toBe(false);
    expect(MOCK_STAGING_READINESS.approved_cap_microcredits).toBe(0);
    expect(MOCK_STAGING_READINESS.purposes.every((p) => p.model_id === null && p.candidates.length === 0)).toBe(true);
    expect(JSON.stringify(MOCK_STAGING_READINESS)).not.toMatch(/usd_per|sk-|api[_-]?key/i);
    expect(STAGING_CODE_TEXT.REAL_EXECUTION_DISABLED).toBeTruthy();
  });

  test("production helpers: provenance (only real is AI-generated), waiting_for, ai refusals, media; real mode refused client-side", async () => {
    expect(provenanceKind({ provenance: { kind: "real" } })).toBe("real");
    expect(provenanceKind({ provenance: { kind: "llm" } })).toBeNull();
    expect(provenanceText("real")).toMatch(/AI-generated/);
    for (const k of ["mock", "deterministic", null] as const) expect(provenanceText(k)).not.toMatch(/^AI-generated/);
    expect(readWaiting({ stage: "approval", approval_id: "a1" })).toEqual({ stage: "approval", approval_id: "a1", reason: null });
    expect(readWaiting(null)).toBeNull();
    expect(readAi({ requested_mode: "real", effective_mode: "deterministic", real_gate_refusals: ["NO_APPROVED_SPEND_CAP"] })).toEqual({ requested: "real", effective: "deterministic", refusals: ["NO_APPROVED_SPEND_CAP"] });
    expect(readMedia({ media: [{ asset_sha256: SHA, mime_type: "image/png" }, { sha256: "bad" }, { sha256: "b".repeat(64), mime: "audio/wav" }] })).toEqual([
      { sha: SHA, mime: "image/png", publish: null },
      { sha: "b".repeat(64), mime: "audio/wav", publish: null },
    ]);
    await expect(productionApi.start({ brand_id: "b", pipeline: "whatsapp", ai_mode: "real" }, "k")).rejects.toThrow(/a person confirms its highest cost/);
    expect(() => productionApi.get("../x")).toThrow();
    for (const f of [MOCK_PRODUCTION_RUN, MOCK_PRODUCTION_RUNS]) expect(validateWire(f, "$", opaqueFor("production/runs")).ok).toBe(true);
    expect(MOCK_PRODUCTION_RUN.stages).toHaveLength(19);
    expect(MOCK_PRODUCTION_RUN.stages.some((s) => provenanceKind(s) === "real")).toBe(false);
    expect(MOCK_PRODUCTION_RUN.published).toBe(false);
  });

  test("nav: one Production Runs entry in Workspace", () => {
    const hits = NAV_GROUPS.flatMap((g) => g.items.filter((i) => i.href === "/production").map(() => g.label));
    expect(hits).toEqual(["Workspace"]);
  });
});

test.describe("B9-5 pages offline", () => {
  test("/api/dev-principal: labels only, cross-origin choice refused, unknown label refused, no token in any body", async ({ request, baseURL }) => {
    const g = await request.get("/api/dev-principal");
    expect(g.ok()).toBe(true);
    const body = (await g.json()) as Record<string, unknown>;
    expect(Array.isArray(body.labels)).toBe(true);
    expect(body).not.toHaveProperty("token");
    const cross = await request.post("/api/dev-principal", { data: { label: "default" }, headers: { origin: "http://evil.example" } });
    expect(cross.status()).toBe(403);
    const unknown = await request.post("/api/dev-principal", { data: { label: "not-configured" }, headers: { origin: baseURL as string } });
    expect(unknown.status()).toBe(422);
    expect(unknown.headers()["set-cookie"] ?? "").not.toContain("bn_dev_principal");
  });

  test("/providers: staging readiness is read-only (missing items, routes, cap 0, no controls)", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/providers");
    const st = page.getByTestId("staging-readiness");
    await expect(st).toBeVisible();
    await expect(st).toHaveAttribute("data-ready", "false");
    await expect(st).toHaveAttribute("data-real", "DISABLED");
    await expect(page.getByTestId("staging-cap")).toContainText("USD 0.00");
    await expect(page.getByTestId("staging-missing").locator("li")).toHaveCount(2);
    await expect(page.getByTestId("staging-missing")).toContainText("REAL_EXECUTION_DISABLED");
    await expect(page.getByTestId("staging-purposes").locator("tbody tr")).toHaveCount(2);
    await expect(page.getByTestId("staging-usage")).toContainText("Non billable");
    await expect(page.getByTestId("staging-reports-empty")).toBeVisible();
    await expect(page.getByTestId("staging").getByRole("button", { name: FORBIDDEN })).toHaveCount(0);
    await expect(page.getByTestId("staging")).not.toContainText(/usd_per|per 1M/i);
    expect(calls).toEqual([]);
  });

  test("/media: carousel and voiceover actions exist, rendering disabled offline with a reason; lifecycle offline text", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/media");
    await expect(page.getByTestId("brand-scope-single")).toBeVisible();
    const action = page.getByTestId("render-action");
    await expect(action).toBeDisabled();
    await expect(action.locator("option[value=carousel]")).toHaveCount(1);
    await expect(action.locator("option[value=voiceover]")).toHaveText(/not sent/);
    await expect(page.getByTestId("render-submit")).toBeDisabled();
    await expect(page.getByTestId("render-disabled-reason")).toContainText("Offline Demo Mode");
    await page.getByTestId("media-asset-toggle").first().click();
    await expect(page.getByTestId("asset-lifecycle").first()).toHaveAttribute("data-state", "OFFLINE");
    expect(calls).toEqual([]);
  });

  test("/production: 19 stages with provenance, waiting_for links to /approvals, real mode disabled, start/advance disabled offline", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/");
    await page.getByRole("link", { name: "Production Runs", exact: true }).click();
    await expect(page).toHaveURL(/\/production$/);
    await expect(page.locator("h1")).toHaveText("Production Runs");
    await expect(page.getByTestId("production-submit")).toBeDisabled();
    await expect(page.getByTestId("production-disabled-reason")).toContainText("Offline Demo Mode");
    const real = page.getByTestId("production-ai-mode").locator("option[value=real]");
    await expect(real).toBeDisabled();
    await expect(real).toContainText("is started under Create content, where a person confirms its highest cost");
    const run = page.getByTestId("production-run");
    await expect(run).toHaveCount(1);
    await expect(run).toHaveAttribute("data-status", "AWAITING_APPROVAL");
    await run.getByTestId("production-run-toggle").click();
    const stages = run.getByTestId("production-stage");
    await expect(stages).toHaveCount(19);
    await expect(run.locator("[data-testid=production-stage][data-provenance=real]")).toHaveCount(0);
    await expect(run.getByTestId("production-stages")).not.toContainText(/AI-generated \(real/);
    await expect(run.getByTestId("production-waiting").getByRole("link", { name: "Approvals" })).toHaveAttribute("href", "/approvals");
    await expect(run.getByTestId("production-ai")).toContainText("No real-execution gate refusal");
    await expect(run.getByTestId("production-published")).toHaveText("no");
    await expect(run.getByTestId("production-advance")).toBeDisabled();
    await expect(run.getByTestId("production-advance-reason")).toContainText("Offline Demo Mode");
    await expect(page.getByTestId("dev-principal")).toHaveCount(0);
    expect(calls).toEqual([]);
  });

});
