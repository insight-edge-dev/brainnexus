/**
 * Batch 5 lane D offline checks: /research (W02/W03), /providers (read-only readiness), the W16/W17 analytics forms,
 * the W29/W30 forms, their client validators, and that every exported offline fixture is synthetic.
 */
import { expect, test, type Page } from "@playwright/test";
import { validateWire } from "../src/contracts/validate";
import { attributionErrors, eventRow, metricsErrors, obsRow } from "../src/lib/analytics-client";
import { backfillErrors, recordRow, signalRow, signalsErrors, sourceRow } from "../src/lib/research-client";
import { creditRunErrors, opRow, priceRow, usageRecordErrors, usageRunErrors } from "../src/lib/usage-client";
import * as ANALYTICS from "../src/mock/analytics";
import * as DATA from "../src/mock/data";
import * as OPERATIONS from "../src/mock/operations";
import * as PROVIDERS from "../src/mock/providers";
import * as RESEARCH from "../src/mock/research";
import * as USAGE from "../src/mock/usage";
import * as WORKFLOWS from "../src/mock/workflows";

async function noBackend(page: Page): Promise<string[]> {
  const calls: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    calls.push(route.request().url());
    return route.abort();
  });
  return calls;
}

const FORBIDDEN = /approve|reject|apply|publish|activate|enable|disable|charge|bill|top.?up|purchase|buy|test.?call|\bgo\b/i;

test.describe("research (W02/W03) offline", () => {
  test("runs, HELD reasons with W04 routing, coverage Missing never 0, no backend call", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/research");
    await expect(page.locator("h1")).toHaveText("Research");
    await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
    await expect(page.getByTestId("w02-run")).toHaveCount(2);
    await expect(page.getByTestId("w03-run")).toHaveCount(4);
    for (const code of ["SOURCE_NOT_AUTHORIZED", "CONFLICTING_EVIDENCE", "PENDING_EVIDENCE", "NO_CANDIDATE_SIGNAL"]) {
      await expect(page.locator(`[data-testid="research-held"][data-code="${code}"]`)).toHaveCount(1);
    }
    const sna = page.locator('[data-testid="research-held"][data-code="SOURCE_NOT_AUTHORIZED"]');
    await expect(sna).toHaveAttribute("data-route-to", "W04");
    await expect(sna.getByTestId("research-route")).toContainText("entered by hand");
    await expect(page.locator('[data-testid="research-held"][data-code="CONFLICTING_EVIDENCE"]')).toHaveAttribute("data-route-to", "");
    const coverage = page.getByTestId("w02-coverage");
    await expect(coverage.getByTestId("research-missing")).toHaveCount(2);
    for (const m of await coverage.getByTestId("research-missing").all()) {
      await expect(m).toHaveText("Missing");
      await expect(m).not.toContainText("0");
    }
    await expect(page.getByTestId("w02-records-table").getByTestId("research-missing")).toHaveCount(1);
    await expect(page.getByTestId("w03-queue").getByTestId("queue-dispatch")).toHaveText("Not dispatched");
    await expect(page.getByTestId("w03-held-clarification")).toContainText("sample contested topic");
    await expect(page.getByTestId("synthetic-label").first()).toBeVisible();
    expect(calls).toEqual([]);
  });

  test("connector registry: manual/synthetic admitted, real disabled pending owner, no enable control", async ({ page }) => {
    await noBackend(page);
    await page.goto("/research");
    const reg = page.getByTestId("research-connectors");
    await expect(reg).toHaveAttribute("data-real-enabled", "false");
    await expect(reg.locator('[data-testid="research-connector"][data-admitted="true"]')).toHaveCount(2);
    const real = reg.locator('[data-testid="research-connector"][data-kind="real"]');
    await expect(real).toHaveCount(12);
    for (const r of await real.all()) {
      await expect(r).toHaveAttribute("data-admitted", "false");
      await expect(r).toHaveAttribute("data-entitlement", "UNKNOWN_PENDING_OWNER");
      await expect(r.getByTestId("connector-admitted")).toHaveText("Switched off");
    }
    await expect(reg.locator("button, input, select")).toHaveCount(0);
    await expect(page.locator("main").getByRole("button", { name: FORBIDDEN })).toHaveCount(0);
    // the form offers only admitted connectors
    const opts = page.getByTestId("w02-sources").locator('select[data-field="connector_id"] option');
    expect((await opts.evaluateAll((all) => all.map((x) => (x as HTMLOptionElement).value))).sort()).toEqual(["manual_import", "synthetic_fixture"]);
    expect((await opts.allTextContents()).sort()).toEqual(["Made-up fixture", "Manual import"]);
  });

  test("forms: offline submit disabled; validation errors shown and cleared", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/research");
    const w02 = page.getByTestId("w02-form");
    await expect(w02).toContainText("not possible in the offline demonstration");
    await expect(page.getByTestId("w02-submit")).toBeDisabled();
    await expect(page.getByTestId("w02-form-errors")).toHaveCount(0);
    await page.getByTestId("w02-demand-end").fill("2020-01-01T00:00:00.000Z");
    await expect(page.getByTestId("w02-form-errors")).toContainText("Demand window: end must be after start");
    await page.getByTestId("w02-demand-end").fill("2026-12-01T00:00:00.000Z");
    // a blank record value needs a missing reason (never 0)
    await page.getByTestId("w02-records").locator('input[data-field="value"]').first().fill("");
    await expect(page.getByTestId("w02-form-errors")).toContainText("missing value needs a missing reason");
    await page.getByTestId("w02-records").locator('input[data-field="missing_reason"]').first().fill("sample: no value in export");
    await expect(page.getByTestId("w02-form-errors")).toHaveCount(0);
    await expect(page.getByTestId("w03-submit")).toBeDisabled();
    await page.getByTestId("w03-signals").locator('input[data-field="expires_at"]').first().fill("2026-12-01T00:00:00.000Z");
    await expect(page.getByTestId("w03-form-errors")).toContainText("expires at must be after observed at");
    expect(calls).toEqual([]);
  });
});

test.describe("providers offline", () => {
  test("read-only readiness: DISABLED banner, cap 0, no control, configured is a reference only", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/providers");
    await expect(page.locator("h1")).toHaveText("Provider Readiness");
    await expect(page.getByTestId("real-execution")).toHaveAttribute("data-state", "DISABLED");
    await expect(page.getByTestId("real-execution")).toContainText("DISABLED");
    const rows = page.getByTestId("provider-row");
    // 3 since home lane E: the offline sample mirrors the backend registry, which now includes the HeyGen pilot row.
    await expect(rows).toHaveCount(3);
    // Real providers: approved cap 0. The mock's cap is the synthetic sandbox allowance, labelled as such.
    for (const r of await page.locator('[data-testid="provider-row"][data-kind="real"]').all())
      await expect(r.getByTestId("provider-cap")).toHaveAttribute("data-state", "ZERO");
    await expect(page.locator('[data-testid="provider-row"][data-kind="mock"]').getByTestId("provider-cap")).toHaveAttribute("data-state", "SYNTHETIC");
    const openai = page.locator('[data-testid="provider-row"][data-provider="openai"]');
    await expect(openai).toHaveAttribute("data-enabled", "false");
    await expect(openai.getByTestId("provider-kind")).toHaveText("Real (disabled)");
    await expect(openai.getByTestId("provider-configured")).toHaveText("No reference");
    await expect(openai.getByTestId("provider-circuit")).toHaveText("Closed");
    await expect(page.locator("main").locator("button, input, select, textarea")).toHaveCount(0);
    await expect(page.getByTestId("synthetic-label").first()).toBeVisible();
    expect(calls).toEqual([]);
  });
});

test.describe("analytics W16/W17 and usage/credit forms offline", () => {
  test("W16/W17 forms render, cannot submit offline, and show validation errors", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/analytics");
    await page.getByText("Enter figures by hand").click();
    await page.getByText("Enter visits and enquiries by hand").click();
    await expect(page.getByTestId("w16-form")).toBeVisible();
    await expect(page.getByTestId("w17-form")).toBeVisible();
    await expect(page.getByTestId("w16-submit")).toBeDisabled();
    await expect(page.getByTestId("w17-submit")).toBeDisabled();
    await expect(page.getByTestId("w16-form-errors")).toHaveCount(0);
    await page.getByTestId("w16-observations").locator('input[data-field="metric"]').first().fill("Views");
    await expect(page.getByTestId("w16-form-errors")).toContainText("metric has an invalid format");
    await page.getByTestId("w17-events").locator('input[data-field="link_tag"]').first().fill("BAD TAG");
    await expect(page.getByTestId("w17-form-errors")).toContainText("link tag has an invalid format");
    await expect(page.locator("main").getByRole("button", { name: /approve|reject|apply|publish|activate|go\b/i })).toHaveCount(0);
    expect(calls).toEqual([]);
  });

  test("W29 forms: non-synthetic usage needs zero quantity; trace required", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/usage");
    await expect(page.getByTestId("w29-record-submit")).toBeDisabled();
    await expect(page.getByTestId("w29-run-submit")).toBeDisabled();
    await expect(page.getByTestId("w29-record-form-errors")).toHaveCount(0);
    await page.getByTestId("w29-form-source").selectOption("RECORDED_EXPORT");
    await page.getByTestId("w29-form-synthetic").uncheck();
    await expect(page.getByTestId("w29-record-form-errors")).toContainText("real spending is switched off");
    await page.getByTestId("w29-form-quantity").fill("0");
    await expect(page.getByTestId("w29-record-form-errors")).toHaveCount(0);
    await page.getByTestId("w29-form-task").fill("");
    await expect(page.getByTestId("w29-record-form-errors")).toContainText("TRACE_REQUIRED");
    expect(calls).toEqual([]);
  });

  test("W30 form: synthetic credits only, no forbidden wording on controls", async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto("/credits");
    const form = page.getByTestId("w30-run-form");
    await expect(form).toContainText("not money");
    await expect(page.getByTestId("w30-run-submit")).toBeDisabled();
    await expect(form.locator('input[data-field="supplier_cost_microcredits"]')).toHaveCount(0);
    await expect(page.locator("main").getByRole("button", { name: /charge|bill|top.?up|activate|approve|resolve|pay|purchase|buy|publish/i })).toHaveCount(0);
    expect(calls).toEqual([]);
  });
});

test.describe("lane D client validators mirror the backend", () => {
  const B = "brand-a";
  test("research", () => {
    const ok = { brandId: B, trigger: "missing_coverage", demandStart: "2025-12-01T00:00:00.000Z", demandEnd: "2026-12-01T00:00:00.000Z", contentStart: "", contentEnd: "", sources: [sourceRow(0)], records: [{ ...recordRow(0), value: "1" }], note: "" };
    expect(backfillErrors(ok)).toEqual([]);
    expect(backfillErrors({ ...ok, sources: [] }).join()).toContain("at least one source");
    expect(backfillErrors({ ...ok, sources: [sourceRow(0), sourceRow(0)] }).join()).toContain("duplicate source_id");
    expect(backfillErrors({ ...ok, contentStart: "2026-01-01T00:00:00.000Z" }).join()).toContain("needs both bounds");
    expect(backfillErrors({ ...ok, records: [recordRow(0)] }).join()).toContain("missing reason");
    expect(backfillErrors({ ...ok, records: [{ ...recordRow(0), value: "1", missing_reason: "abc" }] }).join()).toContain("only a missing");
    expect(backfillErrors({ ...ok, demandStart: "2026-02-30T00:00:00.000Z" }).join()).toContain("Demand window: start");
    const sig = { brandId: B, trigger: "manual_observation", sources: [sourceRow(0)], signals: [{ ...signalRow(0), topic: "abc", claim: "abc" }], note: "" };
    expect(signalsErrors(sig)).toEqual([]);
    expect(signalsErrors({ ...sig, trigger: "missing_coverage" }).join()).toContain("choose one of the list");
    expect(signalsErrors({ ...sig, note: "no" }).join()).toContain("Note");
  });

  test("analytics W16/W17", () => {
    const m = { brandId: B, trigger: "manual_import", start: "2026-12-01T00:00:00.000Z", end: "2026-12-08T00:00:00.000Z", observations: [{ ...obsRow(0), value: "3", channel_id: "c-1" }], note: "" };
    expect(metricsErrors(m)).toEqual([]);
    expect(metricsErrors({ ...m, observations: [{ ...obsRow(0), channel_id: "c-1" }] }).join()).toContain("missing reason");
    expect(metricsErrors({ ...m, end: m.start }).join()).toContain("end must be after start");
    const a = { brandId: B, trigger: "verified_outcome", start: m.start, end: m.end, compStart: "", compEnd: "", events: [eventRow(0)], note: "" };
    expect(attributionErrors(a)).toEqual([]);
    expect(attributionErrors({ ...a, events: [{ ...eventRow(0), source: "recorded_export" }] }).join()).toContain("source must be one of");
  });

  test("usage and credits", () => {
    const r = { brandId: B, providerId: "mock-llm", requestId: "r1", lineId: "l1", meter: "m", unit: "u", quantity: "5", outcome: "SUCCEEDED", taskId: "t1", executionId: "", roleId: "", capabilityId: "", source: "SYNTHETIC", synthetic: true, occurredAt: "2026-12-18T09:00:00.000Z" };
    expect(usageRecordErrors(r)).toEqual([]);
    expect(usageRecordErrors({ ...r, synthetic: false }).join()).toContain("marked as test data");
    expect(usageRecordErrors({ ...r, source: "RECORDED_EXPORT", synthetic: false }).join()).toContain("real spending is switched off");
    expect(usageRecordErrors({ ...r, source: "RECORDED_EXPORT", synthetic: false, quantity: "" }).join()).toContain("real spending is switched off");
    expect(usageRecordErrors({ ...r, source: "RECORDED_EXPORT", synthetic: false, quantity: "0.000" })).toEqual([]);
    expect(usageRecordErrors({ ...r, taskId: "" }).join()).toContain("TRACE_REQUIRED");
    expect(usageRunErrors({ brandId: B, trigger: "authorized_request", start: "2026-12-02T00:00:00.000Z", end: "2026-12-01T00:00:00.000Z", traceTaskId: "", traceExecutionId: "", weights: [] }).join()).toContain("end must be after start");
    const c = { brandId: B, trigger: "authorized_request", operations: [opRow(0)], prices: [priceRow()], note: "" };
    expect(creditRunErrors(c)).toEqual([]);
    expect(creditRunErrors({ ...c, prices: [{ ...priceRow(), rate_microcredits: "5" }] }).join()).toContain("PENDING_OWNER rate stays blank");
    expect(creditRunErrors({ ...c, prices: [{ ...priceRow(), rate_status: "SYNTHETIC" }] }).join()).toContain("positive whole number");
    expect(creditRunErrors({ ...c, operations: [{ ...opRow(0), amount_microcredits: "-1" }] }).join()).toContain("whole number");
    expect(creditRunErrors({ ...c, operations: [], prices: [] }).join()).toContain("at least one");
  });
});

test.describe("offline fixtures", () => {
  /** Every key named `synthetic` anywhere in every exported fixture is true; list envelopes say synthetic: true. */
  test("every exported offline fixture is synthetic and wire-valid", () => {
    const modules = { ANALYTICS, DATA, OPERATIONS, PROVIDERS, RESEARCH, USAGE, WORKFLOWS };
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
        if (typeof value === "function") continue;
        n++;
        walk(value, `${mod}.${name}`);
        if (value && typeof value === "object" && !Array.isArray(value) && "items" in value) {
          expect((value as { synthetic?: unknown }).synthetic, `${mod}.${name}`).toBe(true);
        }
      }
    }
    expect(n).toBeGreaterThan(10);
    expect(bad).toEqual([]);
    for (const v of [RESEARCH.MOCK_RESEARCH_RUNS, RESEARCH.MOCK_RESEARCH_CONNECTORS, PROVIDERS.MOCK_PROVIDERS]) expect(validateWire(v)).toEqual({ ok: true });
  });
});
