/** Node-only unit tests for the home lane E helpers (no browser page is opened). */
import { expect, test } from "@playwright/test";
import { NOT_REPORTED, countText, flagText, isReported, reported } from "../src/lib/reported";
import { formatInrMinor, workTitle } from "../src/lib/format";
import { providerChecks } from "../src/components/views/ProviderReadinessCards";
import { compareSafety } from "../src/components/SafetyBackendCheck";
import { countsFrom } from "../src/components/ui/StageProgress";
import type { ProviderHealthList } from "../src/lib/providers-client";

test.describe("reported-value helpers never invent a default", () => {
  test("flags, scalars, counts", () => {
    expect(flagText(true)).toBe("ON");
    expect(flagText(false)).toBe("OFF");
    expect(flagText(undefined)).toBe(NOT_REPORTED);
    expect(flagText(null)).toBe(NOT_REPORTED);
    expect(reported(0)).toBe("0");
    expect(reported(undefined)).toBe(NOT_REPORTED);
    expect(reported("")).toBe(NOT_REPORTED);
    expect(countText(0)).toBe("0");
    expect(countText(undefined)).toBe(NOT_REPORTED);
    expect(countText(Number.NaN)).toBe(NOT_REPORTED);
    expect(isReported(0)).toBe(true);
    expect(isReported(undefined)).toBe(false);
  });

  test("formatInrMinor: absent is not ₹0.00", () => {
    expect(formatInrMinor(0)).toBe("₹0.00");
    expect(formatInrMinor(12345)).toBe("₹123.45");
    expect(formatInrMinor(undefined)).toBe(NOT_REPORTED);
    expect(formatInrMinor(null)).toBe(NOT_REPORTED);
  });
});

const LIST: ProviderHealthList = {
  items: [
    { provider_id: "openai", kind: "real", decision: "CORE_AFTER_APPROVAL", enabled: false, configured: false, circuit_state: "CLOSED", last_error_kind: null, supported_operations: ["text"], approved_cap_microcredits: 0, real_calls_total: 0, synthetic: false },
    { provider_id: "heygen", kind: "real", decision: "SCOPE_AFTER_APPROVAL", enabled: true, configured: true, circuit_state: "CLOSED", last_error_kind: null, supported_operations: ["video"], approved_cap_microcredits: 10, real_calls_total: 0, synthetic: false },
  ],
  real_execution: "DISABLED",
  checked_at: "2026-12-21T10:00:00.000Z",
};

test.describe("provider readiness checks", () => {
  test("openai: every disabled field is a blocker", () => {
    const r = providerChecks(LIST, "openai");
    expect(r.ready).toBe(false);
    expect(r.checks.filter((c) => !c.pass).map((c) => c.id).sort()).toEqual(["cap", "credential", "enabled", "real-execution"]);
  });
  test("a provider passing every per-provider check is still not ready while real execution is DISABLED", () => {
    const r = providerChecks(LIST, "heygen");
    expect(r.ready).toBe(false);
    expect(r.checks.filter((c) => !c.pass).map((c) => c.id)).toEqual(["real-execution"]);
    expect(providerChecks({ ...LIST, real_execution: "ENABLED" }, "heygen").ready).toBe(true);
  });
  test("an unregistered provider is not ready and says so", () => {
    const r = providerChecks(LIST, "nope");
    expect(r.item).toBeNull();
    expect(r.ready).toBe(false);
    expect(r.checks).toHaveLength(1);
  });
  test("the mock provider never counts as a real adapter", () => {
    const r = providerChecks({ ...LIST, items: [{ ...LIST.items[1], provider_id: "mock", kind: "mock" }], real_execution: "ENABLED" }, "mock");
    expect(r.checks.find((c) => c.id === "real-kind")?.pass).toBe(false);
    expect(r.ready).toBe(false);
  });
});

test.describe("safety cross-check", () => {
  test("agreement, mismatch and missing are distinguished", () => {
    expect(compareSafety({ production: "HOLD", live_publishing: false, paid_usage: false, spend_cap_minor: 0 })).toEqual({ mismatched: [], missing: [] });
    expect(compareSafety({ production: "HOLD", live_publishing: true, paid_usage: false, spend_cap_minor: 0 }).mismatched.map((m) => m.name)).toEqual(["live publishing"]);
    expect(compareSafety({ production: "HOLD", paid_usage: false, spend_cap_minor: 100 }).mismatched.map((m) => m.name)).toEqual(["spend cap"]);
    expect(compareSafety({}).missing).toHaveLength(4);
  });
});

test.describe("stage counts", () => {
  test("stages win over summaries; empty is null (not reported)", () => {
    expect(countsFrom({ stages: [{ status: "PASS" }, { status: "PASS" }, { status: "HELD" }] })).toEqual({ PASS: 2, HELD: 1 });
    expect(countsFrom({ status_counts: [{ status: "PASS", count: 4 }, { status: "BLOCKED", count: 14 }] })).toEqual({ PASS: 4, BLOCKED: 14 });
    expect(countsFrom({ counts: { PASS: 1 } })).toEqual({ PASS: 1 });
    expect(countsFrom({ counts: {}, status_counts: [], stages: [] })).toBeNull();
  });
});

test("the title of a task is its subject, without the order to the Brain and without codes", () => {
  expect(workTitle("Topic: Feed the starter Create educational whatsapp content explaining Feed the starter.")).toBe("Feed the starter");
  expect(workTitle("Topic: Cooling a loaf\n\nRun the standard content pipeline for youtube: Cooling a loaf.")).toBe("Cooling a loaf");
  expect(workTitle("Monitor and verify live signals for brand demo-a-brand (manual_observation)")).toBe("What was noticed is checked");
  expect(workTitle("Prepare the decision cockpit report for brand demo-a-brand (manual_start)")).toBe("Prepare the decision cockpit report");
  expect(workTitle("Bread for brand new bakers (part 2)")).toBe("Bread for brand new bakers (part 2)");
  expect(workTitle("  ")).toBe("Subject not recorded");
});
