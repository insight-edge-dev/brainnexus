/**
 * Node-only unit tests (no browser page is opened) — Mission 37 lane A1.
 *
 * Connected action summaries on /policy, /handoffs, /calendar and /evidence show the counts exactly as the backend
 * reported them. A field the backend left out reads "not reported" (ADR-0068 PROPOSED pattern from home lane E);
 * it is never shown as 0. A reported 0 (or an empty list) is still shown as 0.
 */
import { expect, test } from "@playwright/test";
import { NOT_REPORTED, lengthText, percentText } from "../src/lib/reported";
import { policyActionSummary } from "../src/components/views/PolicyView";
import { handoffPassportSummary } from "../src/components/views/HandoffsView";
import { calendarProposalCounts } from "../src/components/views/CalendarView";
import { evidenceCountsSummary } from "../src/components/views/EvidenceView";

test.describe("list and ratio helpers", () => {
  test("lengthText: absent list is not reported, empty list is 0", () => {
    expect(lengthText(undefined)).toBe(NOT_REPORTED);
    expect(lengthText(null)).toBe(NOT_REPORTED);
    expect(lengthText([])).toBe("0");
    expect(lengthText(["a", "b"])).toBe("2");
  });
  test("percentText: absent ratio is not reported, never 0%", () => {
    expect(percentText(undefined)).toBe(NOT_REPORTED);
    expect(percentText(null)).toBe(NOT_REPORTED);
    expect(percentText(Number.NaN)).toBe(NOT_REPORTED);
    expect(percentText(0)).toBe("0%");
    expect(percentText(0.505)).toBe("51%");
  });
});

test.describe("/policy W26 action summary", () => {
  const base = { approval_id: "fx-a", execution_id: "fx-e", spec_workflow_id: "W26", status: "AWAITING_APPROVAL" };
  test("absent lists and counts read not reported", () => {
    const s = policyActionSummary(base);
    expect(s).not.toMatch(/\b0\b/);
    expect(s.match(/not reported/g)).toHaveLength(6);
  });
  test("reported values are shown, including reported zeros", () => {
    const s = policyActionSummary({ ...base, revoked_approval_ids: ["x", "y"], held_entry_ids: [], cancelled_intent_ids: ["c"], retracted_item_ids: [], flagged_approval_ids: [], kept_count: 0 });
    expect(s).toBe("2 approval(s) revoked, 0 entr(y/ies) held, 1 prepared schedule(s) cancelled, 0 memory item(s) retracted, 0 flagged, 0 kept");
  });
  test("a partial response marks only the missing fields", () => {
    const s = policyActionSummary({ ...base, revoked_approval_ids: ["x"] });
    expect(s).toContain("1 approval(s) revoked");
    expect(s).toContain(`${NOT_REPORTED} kept`);
  });
});

test.describe("/handoffs W20 passport summary", () => {
  const base = { approval_id: "fx-a", execution_id: "fx-e", spec_workflow_id: "W20", status: "AWAITING_APPROVAL" };
  test("absent counts read not reported", () => {
    const s = handoffPassportSummary(base);
    expect(s).not.toMatch(/\b0\b/);
    expect(s.match(/not reported/g)).toHaveLength(5);
  });
  test("reported counts (including 0) are shown", () => {
    expect(handoffPassportSummary({ ...base, sources: 3, hypotheses: 0, decisions: 1, excluded: 0, conflicts: 2 })).toBe(
      "3 source(s), 0 labelled hypothes(i/e)s, 1 decision(s), 0 excluded, 2 conflict ticket(s)",
    );
  });
});

test.describe("/calendar W13 proposal counts", () => {
  const base = { approval_id: null, execution_id: "fx-e", spec_workflow_id: "W13", status: "AWAITING_APPROVAL", entry_ids: ["e1"] };
  test("absent counts read not reported", () => {
    expect(calendarProposalCounts(base)).toBe(`excluded ${NOT_REPORTED}, unfilled slots ${NOT_REPORTED}`);
  });
  test("reported counts are shown", () => {
    expect(calendarProposalCounts({ ...base, excluded_count: 0, unfilled_count: 4 })).toBe("excluded 0, unfilled slots 4");
  });
});

test.describe("/evidence W23 snapshot counts", () => {
  test("absent counts map reads not reported", () => {
    expect(evidenceCountsSummary(undefined)).toBe(`counts ${NOT_REPORTED}`);
    expect(evidenceCountsSummary(null)).toBe(`counts ${NOT_REPORTED}`);
  });
  test("absent individual counts read not reported, never 0", () => {
    const s = evidenceCountsSummary({ accepted: 2 });
    expect(s).toContain("2 accepted");
    expect(s).toContain(`${NOT_REPORTED} missing`);
    expect(s).toContain(`${NOT_REPORTED} stale`);
    expect(s).toContain(`${NOT_REPORTED} rejected`);
    expect(s).toContain(`${NOT_REPORTED} in conflict`);
  });
  test("reported zeros are shown as 0", () => {
    expect(evidenceCountsSummary({ accepted: 0, missing: 0, stale: 0, rejected: 0, conflict: 0 })).toBe(
      "0 accepted, 0 missing (kept missing, never zero), 0 stale, 0 rejected, 0 in conflict",
    );
  });
});
