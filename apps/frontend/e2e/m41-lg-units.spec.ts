/**
 * Mission 41 Lane G (operator-approved beyond RC4; sandbox, pre-T00): unit tests of the Learning Center helpers for
 * journey finding 7, "seed a strategy proposal from an approved W16 / W18 result" (Node only, no page). The helpers
 * mirror the backend's input rules for early feedback; the backend stays the authority (ownership, workflow, GO).
 */
import { expect, test } from "@playwright/test";
import { LD_ERROR_TEXT, fromExecutionForm, seedSourceText } from "../src/lib/category-intel";

const EID = "0f8b7c1e-3d0a-4a59-9e57-1d2c3b4a5f60";
const SRC = "6a1d2c3b-4e5f-4a6b-8c7d-9e0f1a2b3c4d";

test.describe("seed from an approved analytics report", () => {
  test("a well-formed request becomes the request body (the citation is never part of it)", () => {
    const ok = fromExecutionForm({ executionId: ` ${EID} `, mix: "squat_basics: 0.5\nrest_days = 0.5", cadence: "3", note: " lean in " });
    expect(ok.errors).toEqual([]);
    expect(ok.warnings).toEqual([]);
    expect(ok.body).toEqual({ execution_id: EID, topic_mix: { squat_basics: 0.5, rest_days: 0.5 }, cadence_per_week: 3, note: "lean in" });
    expect(ok.body && "source" in ok.body).toBe(false);
    const bare = fromExecutionForm({ executionId: EID, mix: "other: 1", cadence: "", note: "  " });
    expect(bare.body).toEqual({ execution_id: EID, topic_mix: { other: 1 }, cadence_per_week: null });
  });

  test("malformed input is refused before any request; uneven shares only warn (the evaluation fails)", () => {
    const bad = fromExecutionForm({ executionId: "not-an-id", mix: "Squat Basics: 0.5", cadence: "30", note: "no" });
    expect(bad.body).toBeNull();
    expect(bad.errors.some((e) => e.startsWith("The number of a performance report"))).toBe(true);
    expect(bad.errors.some((e) => e.includes("small letters"))).toBe(true);
    expect(bad.errors).toContain("Cadence: 1–21 per week.");
    expect(bad.errors).toContain("Note: 3–500 characters, or leave it empty.");
    expect(fromExecutionForm({ executionId: EID, mix: "", cadence: "", note: "" }).errors).toContain("The topic mix needs 1–12 topics.");
    expect(fromExecutionForm({ executionId: EID, mix: "a: 1", cadence: "2.5", note: "" }).errors).toContain("Cadence: a whole number of posts per week (1–21).");
    const uneven = fromExecutionForm({ executionId: EID, mix: "a: 0.4\nb: 0.4", cadence: "", note: "" });
    expect(uneven.errors).toEqual([]);
    expect(uneven.warnings).toEqual(["The shares do not sum to 1: the evaluation will fail."]);
    expect(uneven.body).not.toBeNull();
  });

  test("the server-built citation is summarised; synthetic results say so; other proposals have none", () => {
    const w16 = {
      topic_mix: { a: 1 },
      source: {
        execution_id: EID,
        workflow: "W16",
        verdict: "SYNTHETIC_ONLY",
        approval: { approval_id: SRC, decision: "GO", approver_id: "acme-approver" },
        knowledge_references_total: 7,
        evidence_synthetic_only: true,
        result_synthetic: true,
      },
    };
    expect(seedSourceText(w16)).toBe("cites W16 0f8b7c1e · SYNTHETIC_ONLY · GO by acme-approver · 7 knowledge reference(s) · test data, no evidence");
    const w18 = { source: { execution_id: SRC, workflow: "W18", verdict: "COMPARABLE", approval: { decision: "GO" }, result_synthetic: false } };
    expect(seedSourceText(w18)).toBe("cites W18 6a1d2c3b · COMPARABLE · GO by not reported · knowledge references not reported");
    expect(seedSourceText({ topic_mix: { a: 1 } })).toBeNull();
    expect(seedSourceText({ source: "W16" })).toBeNull();
    expect(seedSourceText({ source: [EID] })).toBeNull();
    expect(seedSourceText(null)).toBeNull();
  });

  test("the refusal codes of the seed route are explained", () => {
    expect(LD_ERROR_TEXT.SOURCE_NOT_APPROVED).toContain("independent GO");
    expect(LD_ERROR_TEXT.NOT_CONVERTIBLE).toContain("performance report");
    expect(LD_ERROR_TEXT.NOT_CONVERTIBLE).toContain("learned about a topic");
    expect(LD_ERROR_TEXT.NOT_FOUND).toBe("Not found in this scope.");
  });
});
