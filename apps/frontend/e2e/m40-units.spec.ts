/** Node-only unit tests for the Mission 40 closure wire rules (no browser page is opened). */
import { expect, test } from "@playwright/test";
import { opaqueFor } from "../src/lib/sandbox-client";
import { validateWire } from "../src/contracts/validate";

const W03 = { audience: { by_signal: { "sig-cricket-trend-001": { segment: "x" } }, total: 1 } };

test("W03 audience.by_signal is keyed by signal id and exempt wherever a W03 payload is returned", () => {
  const exec = { items: [{ result: W03, created_at: "2026-12-23T10:00:00.000Z" }] };
  const run = { items: [{ report: W03 }] };
  expect(validateWire(exec, "$", opaqueFor("brain/executions")).ok).toBe(true);
  expect(validateWire(run, "$", opaqueFor("research/runs")).ok).toBe(true);
  expect(validateWire(run, "$", opaqueFor("readiness")).ok).toBe(true);
});

test("only the signal map is exempt: other keys and timestamps around it are still checked", () => {
  const badKey = { items: [{ result: { audience: { by_signal: {}, BySegment: {} } } }] };
  expect(validateWire(badKey, "$", opaqueFor("brain/executions")).ok).toBe(false);
  const badTs = { items: [{ result: W03, created_at: "2026-12-23T10:00:00.123456Z" }] };
  expect(validateWire(badTs, "$", opaqueFor("brain/executions")).ok).toBe(false);
});

test("Intelligence Hub responses are wire-checked (no blanket exemption)", () => {
  const ok = [{ competitor_id: "c1", created_at: "2026-12-23T10:15:18.235Z", updated_at: "2026-12-23T10:15:18.235Z" }];
  expect(validateWire(ok, "$", opaqueFor("intelligence/competitors?brand_id=b")).ok).toBe(true);
  const micro = [{ competitor_id: "c1", created_at: "2026-12-23T10:15:18.235161Z" }];
  expect(validateWire(micro, "$", opaqueFor("intelligence/competitors?brand_id=b")).ok).toBe(false);
  expect(validateWire([{ competitorId: "c1" }], "$", opaqueFor("intelligence/competitors")).ok).toBe(false);
});
