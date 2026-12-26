/**
 * Batch 7 lane G offline checks: /runs (Central Brain plan + W13/W15/W31-W34 evidence runs), the shell sign-in
 * status, media preview gating, the tolerant /auth/v1/session reader, run-input parsing, preview content-type rules
 * and the new synthetic fixtures. No test talks to a backend: every /api/sandbox and /api/auth request is aborted.
 */
import { expect, test, type Page } from "@playwright/test";
import { validateWire } from "../src/contracts/validate";
import { assetDownloadUrl, findStepOutput, previewKind } from "../src/lib/creative-client";
import { heldReasons, parseRunInput, readOutcomes, readPlan } from "../src/lib/runs-client";
import { formatRemaining, mfaRequiredHeld, readMfa, readSession, sessionDisplayName } from "../src/lib/session-reader";
import * as RUNS from "../src/mock/runs";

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

const FORBIDDEN = /approve|reject|acknowledge|reset|restore|apply|publish|activate|enable|charge|purchase|impersonat|token|bypass|\bgo\b/i;

const BASE_SESSION = {
  session_id: "sess-sample",
  actor_id: "sample-actor",
  roles: ["brand_editor"],
  scope: { tenant_id: "tenant-synthetic-1", brand_id: null, property_id: null },
  audience: "internal",
  human: true,
  auth_method: "oidc",
  idle_expires_in_s: 1800,
  absolute_expires_in_s: 28800,
};

test.describe("workflow runs offline", () => {
  test("/runs: Central Brain plan, step outcomes and held reasons; evidence runs; start disabled; no backend call", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/runs");
    await expect(page.locator("h1")).toHaveText("Workflow Runs");
    await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
    const row = page.getByTestId("runs-brain-row");
    await expect(row).toHaveCount(1);
    await expect(row).toHaveAttribute("data-status", "HELD");
    await expect(page.getByTestId("brain-execution")).toHaveCount(0);
    await page.getByTestId("runs-brain-toggle").click();
    const ex = page.getByTestId("brain-execution");
    await expect(ex).toBeVisible();
    const steps = ex.getByTestId("brain-plan-step");
    await expect(steps).toHaveCount(3);
    await expect(steps.nth(0)).toHaveAttribute("data-outcome", "COMPLETED");
    await expect(steps.nth(1)).toHaveAttribute("data-outcome", "HELD");
    await expect(steps.nth(2)).toHaveAttribute("data-outcome", "NOT_RUN");
    await expect(steps.nth(2)).toHaveAttribute("data-disposition", "BLOCKED_BY_POLICY");
    await expect(ex.getByTestId("brain-held-reasons")).toContainText("Hold: sample hold");
    await expect(ex.getByTestId("brain-held-reasons")).toContainText("Gate pending: sample gate");
    await expect(ex.getByTestId("brain-approval")).toHaveAttribute("data-state", "NONE");
    const ev = page.getByTestId("evidence-run");
    await expect(ev).toHaveCount(1);
    await expect(ev.getByTestId("evidence-step")).toHaveCount(2);
    await expect(ev.getByTestId("evidence-held-reasons")).toContainText("PENDING_OWNER");
    for (const f of await ev.getByTestId("evidence-effect").all()) await expect(f).toHaveAttribute("data-value", "false");
    await expect(page.getByTestId("evidence-submit")).toBeDisabled();
    await expect(page.getByTestId("evidence-input")).toBeDisabled();
    await page.getByTestId("evidence-workflow-select").selectOption("W15");
    await expect(page.getByTestId("evidence-form")).toHaveAttribute("data-workflow", "W15");
    await expect(page.getByTestId("evidence-submit")).toHaveText(/Start W15 run/);
    await expect(page.locator("main").getByRole("button", { name: FORBIDDEN })).toHaveCount(0);
    expect(calls).toEqual([]);
  });

  test("nav has exactly one Workflow Runs link and it opens /runs", async ({ page }) => {
    await noBackend(page);
    await page.goto("/");
    const link = page.getByRole("link", { name: "Workflow Runs", exact: true });
    await expect(link).toHaveCount(1);
    await link.click();
    await expect(page).toHaveURL(/\/runs$/);
  });
});

test.describe("shell sign-in and media offline", () => {
  test("topbar shows Not signed in (link to /session) and no sign-out offline", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/");
    await expect(page.getByTestId("operator-profile")).toHaveAttribute("data-signin", "OFFLINE");
    await expect(page.getByTestId("shell-signin-status")).toHaveText("Not signed in");
    await expect(page.getByTestId("shell-signin-status")).toHaveAttribute("href", "/session");
    await expect(page.getByTestId("shell-sign-out")).toHaveCount(0);
    expect(calls).toEqual([]);
  });

  test("/session offline: build note shown while login is unavailable; sign-in and sign-out disabled", async ({ page }) => {
    await noBackend(page);
    await page.goto("/session");
    await expect(page.getByTestId("auth-build-note")).toContainText("not possible until a sign-in service is set up");
    await expect(page.getByTestId("auth-sign-in")).toBeDisabled();
    await expect(page.getByTestId("auth-sign-out")).toBeDisabled();
  });

  test("/media offline: preview gated (no img/video), no download link", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/media");
    await page.getByTestId("media-asset-toggle").click();
    await expect(page.getByTestId("asset-preview")).toHaveAttribute("data-state", "OFFLINE");
    await expect(page.getByTestId("asset-download")).toHaveCount(0);
    await expect(page.locator("main img, main video, main audio")).toHaveCount(0);
    expect(calls).toEqual([]);
  });
});

test.describe("lane G helpers", () => {
  test("readSession: generated SessionView; optional user, memberships, MFA fields; absent stays not reported", () => {
    const base = readSession(BASE_SESSION);
    expect(base.mfa).toBe("UNKNOWN");
    expect(base.user).toBeNull();
    expect(base.memberships).toBeNull();
    expect(base.mfa_required_roles).toEqual([]);
    expect(sessionDisplayName(base)).toBe("sample-actor");
    const ext = readSession({
      ...BASE_SESSION,
      roles: ["sandbox_approver"],
      user: { user_id: "user-1", issuer: "https://idp.example.invalid", access_token: "never-read" },
      memberships: [{ tenant_id: "tenant-synthetic-1", brand_id: null, property_id: null, roles: ["sandbox_approver"], kind: "internal", current: true }, { roles: ["x"] }],
      mfa: false,
      amr: ["pwd"],
      acr: null,
      mfa_required_roles: ["sandbox_approver"],
      id_token: "never-read",
    });
    expect(ext.user).toEqual({ user_id: "user-1", issuer: "https://idp.example.invalid" });
    expect(ext.memberships).toEqual([{ tenant_id: "tenant-synthetic-1", brand_id: null, property_id: null, roles: ["sandbox_approver"], kind: "internal", current: true }]);
    expect(ext.mfa).toBe("NOT_VERIFIED");
    expect(mfaRequiredHeld(ext)).toEqual(["sandbox_approver"]);
    expect(JSON.stringify(ext)).not.toContain("never-read");
    expect(sessionDisplayName(ext)).toBe(base.actor_id); // the account name; user_id is an internal UUID (Mission 42)
    expect(readSession({ ...BASE_SESSION, mfa: true }).mfa).toBe("VERIFIED");
    // amr alone is not interpreted as MFA: only the backend's declared boolean counts.
    expect(readMfa({ amr: ["otp"] })).toBe("UNKNOWN");
    expect(() => readSession({ actor_id: "x" })).toThrow();
    expect(() => readSession(null)).toThrow();
    expect(formatRemaining(0)).toBe("expired");
    expect(formatRemaining(1800)).toBe("30m");
    expect(formatRemaining(3900)).toBe("1h 5m");
  });

  test("parseRunInput: object only, required keys per workflow, brand/note via form", () => {
    expect(parseRunInput("W34", "")).toEqual({ ok: true, value: {} });
    expect(parseRunInput("W34", "[]").ok).toBe(false);
    expect(parseRunInput("W34", "{bad").ok).toBe(false);
    expect(parseRunInput("W34", '{"brand_id":"x"}').ok).toBe(false);
    const w15 = parseRunInput("W15", "{}");
    expect(w15.ok).toBe(false);
    if (!w15.ok) expect(w15.errors.join(" ")).toContain("asset_intent");
    expect(parseRunInput("W32", '{"niche_config":{}}').ok).toBe(true);
  });

  test("plan/outcome readers tolerate missing and malformed JSON", () => {
    expect(readPlan(null)).toBeNull();
    expect(readPlan({ steps: [{ no_id: 1 }, "x"] })?.steps).toEqual([]);
    expect(readOutcomes([{ step_id: "s1", status: "FAILED", failure: { code: "TIMEOUT", message: "late" } }]).get("s1")?.failure).toBe("TIMEOUT: late");
    expect(heldReasons({ result: null, failure: null })).toEqual([]);
    expect(heldReasons({ result: { holds: ["h"], gates_pending: ["g"] }, failure: { failure_class: "POLICY" } })).toEqual(["Hold: h", "Gate pending: g", "Failure: POLICY"]);
  });

  test("previewKind: only matching raster image / mp4 / webm (+ wav and mp3 audio) types render inline; svg never", () => {
    expect(previewKind("image/png", "image/png")).toBe("image");
    expect(previewKind("video/mp4", "video/mp4")).toBe("video");
    expect(previewKind("image/svg+xml", "image/svg+xml")).toBeNull();
    expect(previewKind("image/png", "text/html")).toBeNull();
    expect(previewKind(null, "image/png")).toBeNull();
    expect(previewKind("audio/wav", "audio/wav")).toBe("audio"); // Batch 9 lane 5: WAV plays inline via /preview (intended)
    expect(previewKind("audio/mpeg", "audio/mpeg")).toBe("audio"); // Mission 44: the paid voice files are MP3
    expect(previewKind("audio/ogg", "audio/ogg")).toBeNull();
    const sha = "a".repeat(64);
    expect(assetDownloadUrl("brand-synthetic-a", sha)).toBe(`/api/sandbox/creative/assets/${sha}/download?brand_id=brand-synthetic-a`);
    expect(assetDownloadUrl("brand-synthetic-a", "../etc")).toBeNull();
    expect(assetDownloadUrl("", sha)).toBeNull();
    const sb = { storyboard_sha256: "x", shots: [] };
    expect(findStepOutput([{ output: { a: 1 } }, { output: sb }], "storyboard")).toEqual(sb);
    expect(findStepOutput([{ output: { nested: sb } }], "storyboard")).toEqual(sb);
    expect(findStepOutput([{ output: sb }], "captions")).toBeNull();
    expect(findStepOutput(null, "storyboard")).toBeNull();
  });

  test("new fixtures are synthetic and wire-valid", () => {
    for (const f of [RUNS.MOCK_BRAIN_EXECUTIONS, RUNS.MOCK_EVIDENCE_RUNS]) {
      expect(validateWire(f).ok).toBe(true);
      expect(f.synthetic).toBe(true);
      for (const i of f.items) expect(i.synthetic).toBe(true);
    }
  });
});
