/** Mission 43: pure checks of the execution pages' helpers (src/lib/executions-client.ts). Synthetic values only. */
import { expect, test } from "@playwright/test";
import { dayAfter, durationText, executionHref, pollEvery, replayEdge, replayStates, usdText } from "../src/lib/executions-client";

const nodes = [
  { id: "a", state: "completed" },
  { id: "b", state: "held" },
  { id: "c", state: "not_started" },
];
const timeline = [
  { at: "2026-12-25T00:00:00Z", node: "a", state: "running" },
  { at: "2026-12-25T00:01:00Z", node: "a", state: "completed" },
  { at: "2026-12-25T00:01:00Z", node: "b", state: "running" },
  { at: "2026-12-25T00:02:00Z", node: "b", state: "held" },
];

test("the replay shows only recorded events, and the present is what the backend reports", () => {
  expect(replayStates(nodes, timeline, 0)).toEqual({ a: "not_started", b: "not_started", c: "not_started" });
  expect(replayStates(nodes, timeline, 1)).toEqual({ a: "running", b: "not_started", c: "not_started" });
  expect(replayStates(nodes, timeline, 3)).toEqual({ a: "completed", b: "running", c: "not_started" });
  expect(replayStates(nodes, timeline, null)).toEqual({ a: "completed", b: "held", c: "not_started" });
  expect(replayStates(nodes, [{ at: "x", node: "gone", state: "failed" }], 1)).not.toHaveProperty("gone");
});

test("a connection is active only into the working step and never turns green behind a failed one", () => {
  expect(replayEdge("completed", "running")).toBe("active");
  expect(replayEdge("completed", "completed")).toBe("taken");
  expect(replayEdge("failed", "completed")).toBe("idle");
  expect(replayEdge("completed", "not_started")).toBe("idle");
});

test("polling: fast while work moves, slow while a person decides, none once finished", () => {
  expect(pollEvery("running", true)).toBe(2000);
  expect(pollEvery("waiting_approval", false)).toBe(15000);
  for (const s of ["completed", "held", "failed", "cancelled"]) expect(pollEvery(s, false)).toBeNull();
});

test("unknown values are said to be unknown, never zero", () => {
  expect(durationText(null)).toBe("not reported");
  expect(durationText(950)).toBe("950 ms");
  expect(durationText(61_000)).toBe("1 min 1 s");
  expect(usdText(null)).toBe("not known");
  expect(usdText(0)).toBe("USD 0.00");
  expect(usdText(4_800)).toBe("USD 0.0048");
});

test("links and date filters", () => {
  expect(executionHref("automation", "x/y")).toBe("/executions/automation/x%2Fy");
  expect(dayAfter("2026-12-31")).toBe("2027-01-01T00:00:00.000Z");
  expect(dayAfter("")).toBeNull();
});
