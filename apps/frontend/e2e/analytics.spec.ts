import { expect, test, type Page } from "@playwright/test";
import { validateWire } from "../src/contracts/validate";
import { optimizationErrors, parseSourceIds } from "../src/lib/analytics-client";
import { MOCK_ANALYTICS_PROPOSALS, MOCK_ANALYTICS_RUNS } from "../src/mock/analytics";

/** Offline Demo Mode must never call the sandbox BFF; record any attempt so the test can assert none happened. */
async function noBackend(page: Page): Promise<string[]> {
  const calls: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    calls.push(route.request().url());
    return route.abort();
  });
  return calls;
}

test.describe("analytics (W16/W17/W18) offline console", () => {
  test("renders the offline sample: safety banner, one h1, named controls, no backend call", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/analytics");
    const banner = page.getByRole("region", { name: "Safety status" });
    await expect(banner).toContainText("Production HOLD");
    await expect(banner).toContainText("Live publishing OFF");
    await expect(page.locator("h1")).toHaveCount(1);
    await expect(page.locator("h1")).toHaveText("Analytics");
    await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
    await expect(page.getByTestId("w16-run")).toHaveCount(2);
    await expect(page.getByTestId("w17-run")).toHaveCount(1);
    await expect(page.getByTestId("w18-proposal")).toHaveCount(2);
    const controls = page.locator("button, a[href], select, input, textarea, [role=button]");
    const n = await controls.count();
    for (let i = 0; i < n; i++) {
      const name = await controls.nth(i).evaluate((el) => {
        const aria = el.getAttribute("aria-label");
        if (aria && aria.trim()) return aria.trim();
        const input = el as HTMLInputElement;
        if (input.labels && input.labels.length) return Array.from(input.labels).map((l) => l.textContent ?? "").join(" ").trim();
        return (el.textContent ?? "").trim();
      });
      expect(name, `control #${i} needs an accessible name`).not.toBe("");
    }
    expect(calls).toEqual([]);
  });

  test("a missing metric shows 'Missing' with its reason, never 0; an empty report stays empty", async ({ page }) => {
    await noBackend(page);
    await page.goto("/analytics");
    const report = page.getByTestId("w16-run").first();
    const missing = report.getByTestId("metric-missing");
    await expect(missing).toHaveCount(1);
    await expect(missing).toContainText("Missing");
    await expect(missing).toContainText("no watch time column");
    await expect(missing.getByTestId("metric-value")).toHaveCount(0);
    const row = report.locator("tr", { has: page.getByTestId("metric-missing") });
    await expect(row.locator("td").nth(1)).not.toHaveText(/^\s*0(\.0+)?\s*/);
    const held = page.getByTestId("w16-run").nth(1);
    await expect(held).toHaveAttribute("data-status", "HELD");
    await expect(held.getByTestId("w16-no-facts")).toContainText("Nothing was estimated");
    await expect(held.getByTestId("run-stop-reason")).toContainText("Insufficient evidence");
    await expect(held.getByTestId("approval-status")).toHaveAttribute("data-state", "HELD");
  });

  test("synthetic, manual and conflicting values are labelled; Telegram and website restrictions shown", async ({ page }) => {
    await noBackend(page);
    await page.goto("/analytics");
    const report = page.getByTestId("w16-run").first();
    const synthetic = report.locator('[data-testid="evidence-class"][data-class="synthetic"]');
    await expect(synthetic).toHaveCount(2);
    for (let i = 0; i < 2; i++) await expect(synthetic.nth(i).getByTestId("synthetic-label")).toHaveText("TEST DATA");
    await expect(report.locator('[data-testid="evidence-class"][data-class="manual"]').first()).toHaveText("Manual evidence");
    await expect(report.getByTestId("provenance").first()).toContainText("offline-sample:");
    await expect(report.getByTestId("w16-conflicts")).toContainText("14 and 16");
    await expect(report.getByTestId("w16-conflicts")).toContainText("never averaged or picked");
    await expect(report.getByTestId("w16-entitlements")).toContainText("Telegram stays reporting-only");
    await expect(report.getByTestId("w16-entitlements")).toContainText("website scope PENDING");
    await expect(report.getByTestId("w16-quarantined")).toContainText("obs-sample-tg-1");
  });

  test("attribution: confidence, evidence ids and a like-for-like comparison as returned", async ({ page }) => {
    await noBackend(page);
    await page.goto("/analytics");
    const run = page.getByTestId("w17-run");
    await expect(run.getByTestId("attribution-confidence")).toHaveCount(2);
    await expect(run.getByTestId("attribution-confidence").first()).toHaveAttribute("data-state", "medium");
    await expect(run.getByTestId("claim-evidence").first()).toContainText("offline-sample:ev-1");
    await expect(run.getByTestId("w17-comparison")).toHaveAttribute("data-state", "COMPARABLE");
    await expect(run.getByTestId("w17-funnels")).toContainText("not defined (zero denominator)");
    await expect(run.getByTestId("w17-rejections")).toContainText("consent withdrawn");
    await expect(run.getByTestId("approval-status")).toHaveAttribute("data-state", "GO");
    await expect(run.getByTestId("approver")).toContainText("named human in Approvals");
    // Batch 5 lane D: the deciding approver's identity and kind as returned by the summary.
    await expect(run.getByTestId("approver")).toHaveAttribute("data-approver-id", "actor-sample-approver");
    await expect(run.getByTestId("approver")).toContainText("actor-sample-approver");
    await expect(run.getByTestId("approver")).toContainText("Sandbox synthetic");
  });

  test("proposals show approval status and UNTESTED hypotheses; nothing applied", async ({ page }) => {
    await noBackend(page);
    await page.goto("/analytics");
    const proposals = page.getByTestId("w18-proposal");
    const pending = proposals.nth(0);
    await expect(pending.getByTestId("approval-status")).toHaveAttribute("data-state", "PENDING");
    await expect(pending.getByTestId("approval-link")).toHaveAttribute("data-state", "PENDING");
    const hyps = pending.getByTestId("hypothesis-status");
    await expect(hyps).toHaveCount(2);
    for (let i = 0; i < 2; i++) await expect(hyps.nth(i)).toHaveText("UNTESTED");
    await expect(pending.getByTestId("w18-variants")).toContainText("applied: no");
    await expect(pending.getByTestId("w18-experiment-record")).toContainText("Inconclusive not run");
    await expect(pending).toContainText("applied: no · published: no");
    const held = proposals.nth(1);
    await expect(held.getByTestId("approval-status")).toHaveAttribute("data-state", "HELD");
    await expect(held.getByTestId("approval-link")).toHaveAttribute("data-state", "none");
    await expect(held.getByTestId("run-stop-reason")).toContainText("not approved by a named human");
  });

  test("no approve, reject, apply, publish or activate control exists", async ({ page }) => {
    await noBackend(page);
    await page.goto("/analytics");
    await expect(page.getByTestId("w18-proposal").first()).toBeVisible();
    await expect(page.getByRole("button", { name: /approve|reject|apply|publish|activate|go\b/i })).toHaveCount(0);
    await expect(page.getByRole("link", { name: /open approvals|view in approvals/i }).first()).toHaveAttribute("href", "/approvals");
  });
});

test("W18 form offline: visible, cannot submit, states that self-approval is refused", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/analytics");
  const form = page.getByTestId("w18-form");
  await expect(form).toBeHidden(); // results first, the forms behind them
  await page.getByText("Ask for a proposal").click();
  await expect(form).toBeVisible();
  await expect(form).toContainText("not possible in the offline demonstration");
  await expect(form.getByTestId("requester-notice")).toContainText("refuses a decision by the requester");
  await expect(page.getByTestId("w18-submit")).toBeDisabled();
  await expect(page.getByTestId("w18-sources")).toBeDisabled();
  expect(calls).toEqual([]);
});

test("W18 client validation mirrors the backend request rules", () => {
  const a = "6f1c2a10-0000-4000-8000-000000000016";
  const b = "6f1c2a10-0000-4000-8000-000000000017";
  expect(parseSourceIds(` ${a}, ${b}\n`)).toEqual([a, b]);
  expect(optimizationErrors("brand-a", [a], "", "")).toEqual([]);
  expect(optimizationErrors("brand-a", [a], "verified_outcomes", "a note")).toEqual([]);
  expect(optimizationErrors("", [a], "", "")).toContain("Choose a brand first");
  expect(optimizationErrors("brand-a", [], "", "").join()).toContain("at least one");
  expect(optimizationErrors("brand-a", [a, b, a, b, a], "", "").join()).toContain("at most 4");
  expect(optimizationErrors("brand-a", [a, a], "", "").join()).toContain("duplicate");
  expect(optimizationErrors("brand-a", [a.toUpperCase()], "", "").join()).toContain("lowercase UUID");
  expect(optimizationErrors("brand-a", [a], "Views", "").join()).toContain("Objective metric");
  expect(optimizationErrors("brand-a", [a], "", "no").join()).toContain("Note");
});

test.describe("analytics offline samples", () => {
  test("pass validateWire, are synthetic, applied/published false", () => {
    for (const [name, list] of Object.entries({ MOCK_ANALYTICS_RUNS, MOCK_ANALYTICS_PROPOSALS })) {
      expect(validateWire(list), name).toEqual({ ok: true });
      expect(list.synthetic, name).toBe(true);
      for (const r of list.items) {
        expect(r.synthetic, r.execution_id).toBe(true);
        expect(r.applied, r.execution_id).toBe(false);
        expect(r.published, r.execution_id).toBe(false);
      }
    }
    expect(MOCK_ANALYTICS_PROPOSALS.items.every((r) => r.spec_workflow_id === "W18")).toBe(true);
  });

  test("every MISSING fact in the samples has a null value and a reason (never 0)", () => {
    const facts = MOCK_ANALYTICS_RUNS.items.flatMap((r) => ((r.report?.facts as Record<string, unknown>[] | undefined) ?? []));
    const missing = facts.filter((f) => f.status === "MISSING");
    expect(missing.length).toBeGreaterThan(0);
    for (const f of missing) {
      expect(f.value).toBeNull();
      expect(typeof f.missing_reason).toBe("string");
    }
  });
});
