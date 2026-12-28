/**
 * Mission 41 lane H (RC4 QA501-Q03-03 owner toggles; QA501-Q07-05 / QA501-Q09-02 change control; sandbox, pre-T00):
 * Node-only unit tests of the console helpers (no page is opened). The backend decides scope, authority, the four
 * states and every hold; these helpers only format what it returned, and these tests pin that they never merge the
 * four states, never invent a value ("not reported") and never put a cap in a toggle request.
 */
import { expect, test } from "@playwright/test";
import type { LearningProposalOut, OwnerToggleStatus, ToggleScopeState } from "../src/contracts/generated";
import { validateWire } from "../src/contracts/validate";
import { formatUtc } from "../src/lib/format";
import {
  approvedText,
  ccText,
  correctable,
  effectsText,
  holdReasons,
  incidentTone,
  isolationText,
  lineageRows,
  liveText,
  liveTone,
  originText,
  recheckText,
  replayText,
  requestedText,
  requestedTone,
  scopeValue,
  stagedText,
  toggleBody,
  toggleFormErrors,
} from "../src/lib/owner-toggles";

const AT = "2026-12-24T03:00:00.000Z";

function provider(over: Partial<ToggleScopeState> = {}): ToggleScopeState {
  return {
    scope: { kind: "provider", scope_kind: "provider", scope_key: "openai", brand_id: null, label: "client provider openai" },
    requested: { state: "ON", effective: "ON", event_id: "e-1", actor_id: "owner-1", reason: "evaluate", recorded_at: AT, inherited_off: null },
    approved: { state: "PARTIAL", records: { owner_verify: { actor_id: "o", recorded_at: AT, expires_at: null }, provider_approve: null, billing_approve: null }, source: "provider activation records" },
    staged: { state: "NOT_STAGED", staging_authorization: null, go: null, staged_limits: "not reported" },
    live: { state: "OFF", real_admitted: false, sandbox_work: "NOT_APPLICABLE", real_blocked_by: ["HUMAN_GO_MISSING", "REAL_EXECUTION_DISABLED"], sandbox_blocked_by: [] },
    ...over,
  };
}

test("the four states read as four different facts; ON requested is never shown as live", () => {
  const p = provider();
  const texts = [requestedText(p.requested), approvedText(p.approved), stagedText(p.staged), liveText(p.live)];
  expect(new Set(texts).size).toBe(4);
  expect(texts[0]).toBe("ON requested by owner-1");
  expect(texts[1]).toBe("PARTIAL (provider activation records)");
  expect(texts[2]).toBe("NOT STAGED");
  expect(texts[3]).toBe("OFF · real work blocked by HUMAN_GO_MISSING, REAL_EXECUTION_DISABLED");
  expect(requestedTone(p.requested)).toBe("ok");
  expect(liveTone(p.live)).toBe("bad"); // requested ON, effective OFF: the tones differ too
});

test("missing values read 'not reported', never a default", () => {
  expect(requestedText(null)).toBe("not reported");
  expect(approvedText(null)).toBe("not reported");
  expect(approvedText({})).toBe("not reported");
  expect(stagedText(undefined)).toBe("not reported");
  expect(stagedText({ state: "NOT_APPLICABLE" })).toBe("not applicable");
  expect(liveText(null)).toBe("not reported");
  expect(requestedText({ state: "NOT_RECORDED", effective: "NOT_RECORDED" })).toBe("no owner request recorded");
  expect(
    requestedText({ state: "NOT_RECORDED", effective: "OFF", inherited_off: { event_id: "e", scope: "client", reason: "pause" } }),
  ).toBe("no owner request recorded · OFF inherited from client");
  expect(effectsText(null)).toBe("no effects recorded");
  expect(effectsText({ cancelled_runs_count: 2 }, "OFF")).toBe(
    "2 queued runs cancelled · not reported schedules paused · not reported publication jobs cancelled · not reported spend reservations released",
  );
  expect(effectsText({ note: "ON records the request only" }, "ON")).toBe("ON records the request only");
});

test("a toggle request names the scope and a reason, and never carries a cap", () => {
  const brand = provider({ scope: { kind: "brand", scope_kind: "all", scope_key: "*", brand_id: "b-1", label: "brand b-1" } });
  const body = toggleBody(brand.scope, "OFF", "  pause the brand  ", "t-1");
  expect(body).toEqual({ tenant_id: "t-1", brand_id: "b-1", scope_kind: "all", scope_key: "*", requested: "OFF", reason: "pause the brand" });
  expect(Object.keys(body).some((k) => /cap|max|limit|microcredit/.test(k))).toBe(false);
  expect(scopeValue(brand.scope)).toBe("b-1|all|*");
  expect(scopeValue(provider().scope)).toBe("|provider|openai");
  expect(toggleFormErrors("ok reason", "x")).toEqual([]);
  expect(toggleFormErrors("no", null)).toHaveLength(2);
  expect(toggleFormErrors("x".repeat(501), "x")).toHaveLength(1);
});

test("a status fixture in the backend's shape passes the wire contract", () => {
  const s: OwnerToggleStatus = {
    tenant_id: "t-1",
    brand_id: null,
    generated_at: AT,
    env: { real_execution_enabled: false, staging_shutdown: false },
    scopes: [provider()],
    events: [{ event_id: "e-1", tenant_id: "t-1", brand_id: null, scope_kind: "provider", scope_key: "openai", requested: "ON", reason: "evaluate", actor_id: "owner-1", created_at: AT, effects: { note: "ON records the request only" }, scope: "client provider openai" }],
    rules: ["ON records the request only"],
  };
  expect(validateWire(s, "$").ok).toBe(true);
});

function proposal(over: Partial<LearningProposalOut> = {}): LearningProposalOut {
  return {
    proposal_id: "11111111-1111-4111-8111-111111111111",
    tenant_id: "t-1",
    scope_level: "brand",
    brand_id: "b-1",
    kind: "retrieval_weighting",
    target_key: "composer.weights",
    version: 2,
    payload: {},
    payload_sha256: "a".repeat(64),
    rationale: "test",
    status: "PROPOSED",
    proposed_by: "editor-1",
    evaluation_label: "not evaluated",
    evaluation_synthetic: true,
    counts_as_evidence: false,
    auto_apply: false,
    fine_tuning: false,
    origin: "human",
    lineage: [{ kind: "memory_item", id: "22222222-2222-4222-8222-222222222222" }],
    change_control: { origin: "human", replayed: false, held: false, hold_codes: [], rechecked: false, next_step: "sandbox replay (evaluate)", label: "x" },
    ...over,
  };
}

test("change control: hold reasons, lineage verdicts and the recheck are shown as recorded", () => {
  const held = proposal({
    status: "HELD",
    hold: {
      stage: "replay",
      reasons: [{ code: "POISONED_LINEAGE", kind: "memory_item", id: "2222", detail: "memory item is quarantined" }, { code: "STALE_BASE" }],
      lineage: [{ kind: "memory_item", id: "2222", verdict: "held", code: "POISONED_LINEAGE", reason: "memory item is quarantined" }],
    },
  });
  expect(holdReasons(held)).toEqual([
    { code: "POISONED_LINEAGE", detail: "memory item is quarantined" },
    { code: "STALE_BASE", detail: ccText("STALE_BASE") },
  ]);
  expect(lineageRows(held)).toEqual([{ kind: "memory_item", id: "2222", verdict: "held", reason: "memory item is quarantined" }]);
  expect(recheckText(held)).toBe("held: not checked again");
  expect(lineageRows(proposal())).toEqual([{ kind: "memory_item", id: "22222222-2222-4222-8222-222222222222", verdict: null, reason: null }]);
  const ok = proposal({ status: "APPROVED", recheck: { verifier: "approver-1", rechecked_at: AT, lineage: [{ kind: "memory_item", id: "3", verdict: "trusted" }] } });
  expect(recheckText(ok)).toBe(`checked again by approver-1, ${formatUtc(AT)}`);
  expect(lineageRows(ok)[0].verdict).toBe("trusted");
  expect(recheckText(proposal())).toBe("not checked again by another person yet");
  expect(originText("self_heal")).toContain("another person must check it");
  expect(originText(undefined)).toBe("not reported");
  expect(ccText(null)).toBe("not reported");
  expect(ccText("SOMETHING_NEW")).toBe("something new");
});

test("replay and self-heal isolation: the replay's own writes are the fact shown; another session's change is named", () => {
  const cc = { replayed: true, replay_wrote_live_state: false, live_state_unchanged: true, concurrent_change: false };
  expect(replayText(cc)).toBe("tried on the test cases · changed nothing in use");
  expect(replayText({ ...cc, live_state_unchanged: false, concurrent_change: true })).toBe(
    "tried on the test cases · changed nothing in use · somebody else changed the settings in use meanwhile (not this try; both are checked again before it is used)",
  );
  expect(replayText({ replayed: true, replay_wrote_live_state: null, live_state_unchanged: null, concurrent_change: null })).toBe("tried on the test cases · not reported");
  expect(replayText({ replayed: false })).toBe("not tried yet");
  expect(replayText(null)).toBe("not tried yet");
  const iso = { live_patch_applied: false, live_state_unchanged: true, authority_unchanged: true, concurrent_change: false, own_writes: {} };
  expect(isolationText(iso)).toBe("the version in use was not changed by the check · the check stored nothing · settings in use as before · permissions as before");
  expect(isolationText({ ...iso, own_writes: { learning_proposals: { inserted: 1, updated: 0, deleted: 0 } } })).toContain("the check stored: learning proposals");
  expect(isolationText({ ...iso, own_writes: null })).toContain("what the check stored: not reported");
  expect(isolationText({ ...iso, authority_unchanged: false, concurrent_change: true })).toContain("permissions are different now · somebody else changed settings or permissions meanwhile");
  expect(isolationText({ ...iso, live_patch_applied: true })).toContain("THE VERSION IN USE WAS CHANGED");
  expect(isolationText(null)).toBe("not reported");
});

test("only HELD proposals of the same kind and target can be corrected; incident tones", () => {
  const list = [
    proposal({ proposal_id: "a", status: "HELD" }),
    proposal({ proposal_id: "b", status: "EVALUATED" }),
    proposal({ proposal_id: "c", status: "HELD", kind: "strategy", target_key: "strategy:topic_mix" }),
  ];
  expect(correctable(list, "retrieval_weighting", "composer.weights").map((p) => p.proposal_id)).toEqual(["a"]);
  expect(correctable(list, "strategy", "strategy:topic_mix").map((p) => p.proposal_id)).toEqual(["c"]);
  expect(correctable(list, "strategy", "strategy:other")).toEqual([]);
  expect([incidentTone("HEALTHY"), incidentTone("CLOSED"), incidentTone("REPAIR_PROPOSED"), incidentTone("OPEN"), incidentTone(null)]).toEqual(["ok", "ok", "warn", "bad", "idle"]);
});
