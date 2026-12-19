/** Node-only unit tests (no browser) for the prototype contracts, API client and UI guards. */
import { expect, test } from "@playwright/test";
import { TASK_STATUSES } from "../src/contracts/types";
import { isUtcTimestamp, validateEnvelope, validateScope, validateWire } from "../src/contracts/validate";
import { ApiError, createApiClient } from "../src/lib/api";
import { approvalDecision, realProviderCallAllowed } from "../src/lib/policy";
import { APPROVAL_QUEUE, PLATFORM_ROWS } from "../src/mock/data";
import * as WORKFLOW_SAMPLES from "../src/mock/workflows";
import * as OPERATION_SAMPLES from "../src/mock/operations";

const goodEnvelope = {
  event_id: "00000000-0000-4000-8000-000000000001",
  event_type: "asset.approved",
  schema_version: "1.0.0",
  tenant_id: "tenant-synthetic-1",
  brand_id: "brand-synthetic-a",
  niche_id: null,
  property_id: "property-synthetic-a1",
  task_id: "task-synthetic-1",
  correlation_id: "corr-synthetic-1",
  causation_id: null,
  actor_id: "human-synthetic",
  occurred_at: "2026-12-18T09:00:00.000Z",
  received_at: "2026-12-18T09:00:01.000Z",
  idempotency_key: "idem-synthetic-1",
  payload_ref: "ref-synthetic-1",
  provenance: { source_id: "src-synthetic" },
  status: "accepted",
  trace_id: "trace-synthetic-1",
};

test.describe("contracts", () => {
  test("task statuses match AGENTS.md list", () => {
    expect([...TASK_STATUSES]).toEqual([
      "NOT_STARTED", "IN_PROGRESS", "IMPLEMENTED", "TESTED", "REVIEW_PENDING", "VERIFIED", "BLOCKED", "HELD", "DEFERRED",
    ]);
  });
  test("valid K01 envelope accepted", () => {
    expect(validateEnvelope(goodEnvelope)).toEqual({ ok: true });
  });
  test("camelCase keys rejected at any depth", () => {
    expect(validateEnvelope({ ...goodEnvelope, tenantId: "x" }).ok).toBe(false);
    expect(validateWire({ provenance: { sourceId: "x" } }).ok).toBe(false);
    expect(validateWire({ items: [{ createdAt: "2026-12-18T09:00:00.000Z" }] }).ok).toBe(false);
  });
  test("non-UTC / non-ms-Z timestamps rejected", () => {
    for (const bad of ["2026-12-18T09:00:00+05:30", "2026-12-18T09:00:00Z", "2026-12-18 09:00:00.000Z", "2026-02-30T00:00:00.000Z", "1734512400"]) {
      expect(isUtcTimestamp(bad), bad).toBe(false);
      expect(validateEnvelope({ ...goodEnvelope, occurred_at: bad }).ok, bad).toBe(false);
    }
    expect(validateWire({ created_at: 1734512400 }).ok).toBe(false);
  });
  test("occurred_at after received_at rejected", () => {
    expect(validateEnvelope({ ...goodEnvelope, occurred_at: "2026-12-18T09:00:02.000Z" }).ok).toBe(false);
  });
  test("missing required field rejected", () => {
    const { trace_id: _omit, ...rest } = goodEnvelope;
    void _omit;
    expect(validateEnvelope(rest).ok).toBe(false);
  });
  test("scope invariants", () => {
    expect(validateScope({ tenant_id: "t", brand_id: null, property_id: null }).ok).toBe(true);
    expect(validateScope({ tenant_id: "t", brand_id: null, property_id: "p" }).ok).toBe(false);
    expect(validateScope(["t", "b", "p"]).ok).toBe(false);
    expect(validateScope({ tenant_id: "t", brand_id: "b" }).ok).toBe(false);
    expect(validateScope({ tenant_id: "", brand_id: null, property_id: null }).ok).toBe(false);
  });
});

test.describe("api client", () => {
  test("mock mode is default and makes no network call", async () => {
    let calls = 0;
    const fetchImpl = (async () => { calls++; throw new Error("network forbidden"); }) as typeof fetch;
    const api = createApiClient({ fetchImpl });
    expect(api.mode).toBe("mock");
    const h = await api.healthz();
    expect(h.synthetic).toBe(true);
    expect(isUtcTimestamp(h.checked_at)).toBe(true);
    const t = await api.createTask({ scope: { tenant_id: "t", brand_id: "b", property_id: null }, task_type: "draft", idempotency_key: "k1" });
    expect(t.synthetic).toBe(true);
    expect(t.status).toBe("NOT_STARTED");
    expect(validateWire(t).ok).toBe(true);
    expect(calls).toBe(0);
  });
  test("invalid request scope rejected before any call", async () => {
    const api = createApiClient({ mode: "mock" });
    await expect(api.createTask({ scope: { tenant_id: "t", brand_id: null, property_id: "p" }, task_type: "d", idempotency_key: "k" })).rejects.toBeInstanceOf(ApiError);
  });
  test("live-local refuses non-loopback base URL", () => {
    expect(() => createApiClient({ mode: "live-local", baseUrl: "https://api.example.com" })).toThrow(ApiError);
  });
  test("live-local rejects camelCase response (stubbed fetch, no network)", async () => {
    const fetchImpl = (async () => new Response(JSON.stringify({ status: "ok", checkedAt: "x" }), { status: 200 })) as typeof fetch;
    const api = createApiClient({ mode: "live-local", baseUrl: "http://127.0.0.1:8000", fetchImpl });
    await expect(api.healthz()).rejects.toBeInstanceOf(ApiError);
  });
});

test.describe("guards", () => {
  test("signal items never approvable, even with an approver", () => {
    for (const item of APPROVAL_QUEUE.filter((i) => i.kind === "signal")) {
      expect(approvalDecision(item, "Named Approver").approvable).toBe(false);
    }
  });
  test("no approver → nothing approvable; synthetic items never approvable", () => {
    for (const item of APPROVAL_QUEUE) {
      expect(approvalDecision(item, null).approvable).toBe(false);
      expect(approvalDecision(item, "Named Approver").approvable).toBe(false);
    }
  });
  test("zero spend cap denies real provider calls", () => {
    expect(realProviderCallAllowed(0)).toBe(false);
    expect(realProviderCallAllowed(1)).toBe(false);
  });
  test("mock platform data: only WhatsApp x7 + YouTube x3 in scope, nothing live", () => {
    const inScope = PLATFORM_ROWS.filter((r) => r.state === "PLANNING_SCOPE_LIVE_OFF");
    expect(inScope.filter((r) => r.platform === "whatsapp")).toHaveLength(7);
    expect(inScope.filter((r) => r.platform === "youtube")).toHaveLength(3);
    expect(inScope).toHaveLength(10);
    expect(PLATFORM_ROWS.every((r) => r.live_enabled === false)).toBe(true);
  });
});

test.describe("W07/W21/W22/W23 wire contract", () => {
  test("every offline sample passes validateWire", () => {
    for (const [name, sample] of Object.entries(WORKFLOW_SAMPLES)) {
      if (typeof sample !== "object") continue;
      expect(validateWire(sample), name).toEqual({ ok: true });
    }
  });

  test("every W01/W06/W11/W24 offline sample passes validateWire and is synthetic", () => {
    const entries = Object.entries(OPERATION_SAMPLES);
    expect(entries.length).toBe(7);
    for (const [name, sample] of entries) {
      expect(validateWire(sample), name).toEqual({ ok: true });
      expect((sample as { synthetic?: boolean }).synthetic, name).toBe(true);
    }
  });

  test("the pre-fix W07 votes map keyed by option ID is rejected; the list form passes", () => {
    const before = validateWire({ votes: { "opt-1": 5, "opt-3": 1 } });
    expect(before.ok).toBe(false);
    expect(!before.ok && before.errors[0]).toContain("$.votes.opt-1: key is not snake_case");
    expect(validateWire({ votes: [{ option_id: "opt-1", votes: 5 }] })).toEqual({ ok: true });
  });

  test("the pre-fix W23 minute timestamps and W22 *_at thresholds are rejected", () => {
    expect(validateWire({ issued_at: "2026-12-18T09:00Z" }).ok).toBe(false);
    expect(validateWire({ rotation_due_at: "2027-03-18T09:00:00Z" }).ok).toBe(false);
    expect(validateWire({ envelope: { scale_up_at: 0.85 } }).ok).toBe(false);
    expect(validateWire({ issued_at: "2026-12-18T09:00:00.000Z", envelope: { scale_up_utilization: 0.85 } })).toEqual({ ok: true });
  });
});
