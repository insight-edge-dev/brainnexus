/**
 * Mission 41 Lane E (operator-approved beyond RC4): pure checks of the benchmark client and view helpers
 * (src/lib/benchmark-client.ts) and the nav entry. No test talks to a backend: helper requests go to an injected
 * fetch; the fixtures are minimal synthetic shapes of the backend contract (never a stored run or a real output).
 */
import { expect, test } from "@playwright/test";
import {
  EVIDENCE_FIELDS,
  NOT_REPORTED_MOCK,
  activationText,
  benchmarkApi,
  costRows,
  countOf,
  deliverableRows,
  evidenceFields,
  fieldText,
  isNotReported,
  matrixChecks,
  matrixRows,
  mockRunBody,
  originView,
  readinessTone,
  runStatusView,
  sampleRows,
  storeUploadsText,
  usdRange,
} from "../src/lib/benchmark-client";
import { NOT_REPORTED } from "../src/lib/reported";
import { NAV_GROUPS, findNav } from "../src/lib/nav";

const A = "a".repeat(64);
const B = "b".repeat(64);
const C = "c".repeat(64);
const RUN = "0f0e0d0c-0b0a-4908-8706-050403020100";

function recorder(status: number, body: unknown) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const f = (async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init });
    return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  }) as unknown as typeof fetch;
  return { f, calls };
}

test("mock run body: always mode mock, scale clamped, no live field can be sent from the console", () => {
  const b = mockRunBody({ brand_id: "brand-1", stage: "full", scale: 9 });
  expect(b).toEqual({ brand_id: "brand-1", stage: "full", mode: "mock", scale: 4 });
  expect(mockRunBody({ brand_id: "b", stage: "smoke", scale: 0 }).scale).toBe(1);
  expect(mockRunBody({ brand_id: "b", stage: "smoke", scale: Number.NaN }).scale).toBe(1);
  const sub = mockRunBody({ brand_id: "b", stage: "full", scale: 2, deliverables: ["D02"], samples: false, repair: false, property_id: "p1" });
  expect(sub).toEqual({ brand_id: "b", stage: "full", mode: "mock", scale: 2, deliverables: ["D02"], samples: false, repair: false, property_id: "p1" });
  for (const k of ["confirm_spend", "max_microcredits", "avatar_id", "presenter_voice_id", "narration_voice_id"]) expect(k in sub).toBe(false);
});

test("client: paths, the idempotency key, ids validated before any request, wire contract enforced", async () => {
  const post = recorder(202, { run_id: RUN, status: "PREPARED", synthetic: true });
  await benchmarkApi.startMock({ brand_id: "brand-1", stage: "smoke", scale: 1 }, "key-1", post.f);
  expect(post.calls[0].url).toBe("/api/sandbox/benchmark/runs");
  expect(post.calls[0].init?.method).toBe("POST");
  expect((post.calls[0].init?.headers as Record<string, string>)["idempotency-key"]).toBe("key-1");
  expect(JSON.parse(String(post.calls[0].init?.body))).toEqual({ brand_id: "brand-1", stage: "smoke", mode: "mock", scale: 1 });
  const none = recorder(200, {});
  await expect(benchmarkApi.startMock({ brand_id: "", stage: "smoke", scale: 1 }, "k", none.f)).rejects.toMatchObject({ errorCode: "VALIDATION_FAILED" });
  await expect(benchmarkApi.run("../etc", none.f)).rejects.toMatchObject({ errorCode: "VALIDATION_FAILED" });
  await expect(benchmarkApi.evidence("not-a-run", none.f)).rejects.toMatchObject({ errorCode: "VALIDATION_FAILED" });
  expect(none.calls).toHaveLength(0);
  const get = recorder(200, { run_id: RUN });
  await benchmarkApi.run(RUN, get.f);
  await benchmarkApi.evidence(RUN, get.f);
  await benchmarkApi.plan("smoke", "live", get.f);
  await benchmarkApi.readiness(get.f);
  expect(get.calls.map((c) => c.url)).toEqual([
    `/api/sandbox/benchmark/runs/${RUN}`,
    `/api/sandbox/benchmark/runs/${RUN}/evidence`,
    "/api/sandbox/benchmark/plan?stage=smoke&mode=live",
    "/api/sandbox/benchmark/readiness",
  ]);
  // a response that breaks the snake_case wire rule is refused, never rendered
  const bad = recorder(200, { counts: { HELD: 1 } });
  await expect(benchmarkApi.readiness(bad.f)).rejects.toMatchObject({ errorCode: "WIRE_CONTRACT" });
});

test("origin and status: only an explicit synthetic=false is real; PREPARED is never accepted", () => {
  expect(originView(true)).toMatchObject({ synthetic: true, label: "SYNTHETIC" });
  expect(originView(undefined).detail).toContain(NOT_REPORTED);
  expect(originView(null).synthetic).toBe(true);
  expect(originView(false)).toMatchObject({ synthetic: false, label: "REAL provider output" });
  expect(originView(false).detail).toContain("pending reconciliation review and independent human acceptance");
  const prepared = runStatusView("PREPARED");
  expect(prepared.label).toBe("Prepared · human acceptance pending");
  expect(prepared.detail).toContain("Nothing is accepted, approved or published");
  expect(runStatusView("DENIED").detail).toContain("network calls 0");
  expect(runStatusView("HELD").detail).toContain("never retried");
  expect(runStatusView(undefined).label).toBe(NOT_REPORTED);
  expect(runStatusView("SOMETHING_NEW").tone).toBe("neutral");
});

test("not reported: an absent value is never shown as zero", () => {
  expect(fieldText(undefined)).toBe(NOT_REPORTED);
  expect(fieldText(null)).toBe(NOT_REPORTED);
  expect(fieldText("")).toBe(NOT_REPORTED);
  expect(fieldText(0)).toBe("0"); // a reported zero stays a zero
  expect(fieldText(NOT_REPORTED_MOCK)).toBe(NOT_REPORTED_MOCK);
  expect(fieldText([])).toBe("none");
  expect(fieldText({ verdict: "HELD", score: 41.5, nested: { x: 1 } })).toBe("verdict: HELD · score: 41.5");
  expect(isNotReported(NOT_REPORTED_MOCK)).toBe(true);
  expect(isNotReported(`${NOT_REPORTED_MOCK}: no stored output`)).toBe(true);
  expect(isNotReported("not applicable: fixed by the definition")).toBe(true);
  expect(isNotReported("PENDING")).toBe(false);
  expect(isNotReported(0)).toBe(false);
});

const RUN_VIEW = {
  mode: "mock",
  stage: "smoke",
  samples: [
    { sample_id: "L1", op: "artwork_image", provider_id: "mock", status: "SUCCEEDED", synthetic: true, assets: [] },
    { sample_id: "L2", op: "narration", provider_id: "mock", status: "SUCCEEDED", synthetic: true, assets: [{ role: "narration_placeholder", sha256: A, mime_type: "audio/wav" }] },
    { sample_id: "L3", op: "presenter", provider_id: "mock", status: "HELD", reason: "AVATAR_CONSENT_MISSING: …", synthetic: false },
    { sample_id: "L4", op: "composed_video", provider_id: "local", status: "PRODUCED", synthetic: true, primary_sha256: B, assets: [{ role: "video", sha256: B, mime_type: "video/mp4" }], validation: { verdict: "PASS" }, duration_ms: 12000 },
  ],
  deliverables: [
    {
      deliverable_id: "D01",
      status: "PRODUCED",
      verdict: "REPAIR_REQUIRED",
      score: 71.5,
      pass_score: 80,
      report_id: "qc-0123456789abcdef",
      synthetic: true,
      primary_sha256: C,
      assets: [{ role: "static", sha256: C, mime_type: "image/png" }],
      criteria: [{ key: "technical_platform", label: "Technical", weight: 0.2, score: 50, failed: true }],
      failed_checks: [{ check_id: "T-SCALE", severity: "major", detail: "preview scale" }],
      mandatory_holds: [],
      content: { content_id: "pr-x", run_status: "COMPLETED", held_stages: [{ index: 5, status: "HELD", reason: "TOPIC_ALREADY_PLANNED" }] },
      repair: { attempts_used: 1, max_attempts: 2 },
    },
  ],
};

test("samples: previews come only from stored assets; a held sample is never labelled real", () => {
  const rows = sampleRows(RUN_VIEW);
  expect(rows.map((r) => r.sampleId)).toEqual(["L1", "L2", "L3", "L4"]);
  expect(rows[0].preview).toBeNull(); // the mock image answer carries no pixels
  expect(rows[0].assets).toBe(0);
  expect(rows[1].preview).toEqual({ sha: A, mime: "audio/wav", kind: "audio" });
  expect(rows[2].origin.synthetic).toBe(true); // HELD: no output, so synthetic=false is not trusted
  expect(rows[2].reason).toContain("AVATAR_CONSENT_MISSING");
  expect(rows[3].preview).toEqual({ sha: B, mime: "video/mp4", kind: "video" });
  expect(rows[3].validation).toBe("PASS");
  expect(sampleRows(null)).toEqual([]);
});

test("deliverables: all twelve rows from the definition, merged with the run; human acceptance always PENDING", () => {
  const def = {
    deliverables: ["D01", "D02", "D10"].map((id) => ({
      deliverable_id: id,
      title: `title ${id}`,
      category: "static_graphic",
      format_key: "social_static",
      platform: "whatsapp",
      aspect: "1:1",
      stages: id === "D02" ? ["full"] : ["smoke", "full"],
    })),
  } as unknown as Parameters<typeof deliverableRows>[0];
  const rows = deliverableRows(def, RUN_VIEW);
  expect(rows).toHaveLength(3);
  const d01 = rows[0];
  expect(d01).toMatchObject({ deliverableId: "D01", inRun: true, status: "PRODUCED", verdict: "REPAIR_REQUIRED", score: 71.5, passScore: 80, humanAcceptance: "PENDING" });
  expect(d01.preview).toEqual({ sha: C, mime: "image/png", kind: "image" });
  expect(d01.criteria).toEqual([{ key: "technical_platform", label: "Technical", weight: 0.2, score: 50, failed: true }]);
  expect(d01.failedChecks[0]).toEqual({ checkId: "T-SCALE", severity: "major", detail: "preview scale" });
  expect(d01.contentId).toBe("pr-x");
  expect(d01.heldStages).toEqual(["5: HELD (TOPIC_ALREADY_PLANNED)"]);
  expect(d01.repair).toBe("1 of 2 attempt(s)");
  expect(rows[1]).toMatchObject({ deliverableId: "D02", inRun: false, status: "not in this run", verdict: null, score: null, preview: null, humanAcceptance: "PENDING" });
  expect(deliverableRows(def, null)[0].status).toBe("no run selected");
  expect(rows.every((r) => r.humanAcceptance === "PENDING")).toBe(true);
});

test("evidence: every field is listed; human acceptance is PENDING whatever an item says; missing reads not reported", () => {
  const ev = {
    items: [
      {
        item_id: "D01",
        human_acceptance: "ACCEPTED",
        usage: NOT_REPORTED_MOCK,
        reconciled_cost: NOT_REPORTED_MOCK,
        client: { tenant_id: "t", client_name: "Client", brand_id: "b", brand_name: "Brand" },
        content_identity: { content_id: "pr-x", status: "PENDING_APPROVAL" },
        dashboard_preview: { available: true, mime_type: "image/png" },
        revision_history: [{ report_id: "qc-1" }, { report_id: "qc-2" }],
        provider_request_id: NOT_REPORTED_MOCK,
      },
    ],
  };
  const f = evidenceFields(ev, "D01");
  expect(f).not.toBeNull();
  expect(f?.map((x) => x.key)).toEqual(EVIDENCE_FIELDS.map((x) => x.key));
  const by = Object.fromEntries((f ?? []).map((x) => [x.key, x]));
  expect(by.human_acceptance.text).toBe("PENDING");
  expect(by.usage).toMatchObject({ text: NOT_REPORTED_MOCK, notReported: true });
  expect(by.client.text).toBe("Client · Brand");
  expect(by.content_identity.text).toBe("pr-x · PENDING_APPROVAL");
  expect(by.dashboard_preview.text).toContain("authorized media proxy");
  expect(by.revision_history.text).toBe("2 QC reports (append-only)");
  expect(by.cloudinary_asset_id).toMatchObject({ text: NOT_REPORTED, notReported: true }); // absent → never invented
  expect(evidenceFields(ev, "D99")).toBeNull();
});

test("costs: PENDING_OWNER stays pending, ESTIMATED shows the range, local work is none", () => {
  expect(usdRange(3, 6)).toBe("USD 3.00–6.00");
  expect(usdRange(0.048, 0.048)).toBe("USD 0.048");
  expect(usdRange("0.0480", "0.0480")).toBe("USD 0.048"); // the backend sends decimal strings (costs.usd)
  expect(usdRange(null, undefined)).toBe(NOT_REPORTED);
  expect(usdRange("not a number", "")).toBe(NOT_REPORTED);
  const rows = costRows({
    lines: [
      { item: "L1", step: "artwork", provider_id: "openai", label: "PENDING_OWNER", max_usd_low: null, max_usd_high: null, derivation: "no owner-verified ceiling" },
      { item: "L3", step: "presenter", provider_id: "heygen", label: "ESTIMATED", max_usd_low: "3.0000", max_usd_high: "6.0000", derivation: "60 s at USD 3–6 / min" },
      { item: "L4", step: "composition", provider_id: null, label: "NONE", derivation: "local" },
    ],
  });
  expect(rows.map((r) => r.maxUsd)).toEqual(["PENDING_OWNER", "USD 3.00–6.00", "none (local work)"]);
  expect(rows[2].providerId).toBe("local");
  // planned uploads vs the Cloudinary GO ceiling: stated when Cloudinary is the store, never a zero for a missing figure
  expect(storeUploadsText({ store_uploads: { planned_uploads: 59, go_max_requests: 10, fits_one_go: false, basis: "measured" } })).toBe(
    "59 planned uploads, one Cloudinary GO request each; one GO allows 10 · does NOT fit one GO: refused before any provider is paid",
  );
  expect(storeUploadsText({ store_uploads: { planned_uploads: null, go_max_requests: 10, fits_one_go: null, basis: "no live definition for this stage" } })).toBe(
    `planned uploads ${NOT_REPORTED} (no live definition for this stage)`,
  );
  expect(storeUploadsText({ store_uploads: null })).toBeNull();
  expect(storeUploadsText(null)).toBeNull();
});

test("readiness matrix: columns in the backend's order, a missing cell reads not reported, presence only", () => {
  const r = {
    checks: [
      { check: "credential_presence", label: "Credential presence (names only)" },
      { check: "kill_switch", label: "Kill switch" },
    ],
    rows: [
      { provider_id: "openai", cells: [{ check: "kill_switch", status: "IMPLEMENTED", detail: "gateway kill switch", source: "connectors/provider_gateway.py" }, { check: "credential_presence", status: "MISSING", detail: "absent" }] },
      { provider_id: "youtube", cells: [{ check: "credential_presence", status: "PENDING_OWNER", detail: "owner" }] },
    ],
  };
  expect(matrixChecks(r).map((c) => c.check)).toEqual(["credential_presence", "kill_switch"]);
  const rows = matrixRows(r);
  expect(rows[0].cells.map((c) => c.status)).toEqual(["MISSING", "IMPLEMENTED"]);
  expect(rows[0].cells[1].source).toBe("connectors/provider_gateway.py");
  expect(rows[1].cells[1]).toMatchObject({ check: "kill_switch", status: NOT_REPORTED, tone: "neutral" });
  expect(readinessTone("READY")).toBe("ok");
  expect(readinessTone("PENDING_OWNER")).toBe("warn");
  expect(readinessTone("HELD")).toBe("bad");
  expect(readinessTone("MISSING")).toBe("bad");
  expect(activationText({ provider_id: "heygen", owner_verify: false, provider_approve: false, billing_approve: false, go: false })).toBe(
    "none recorded (missing: OWNER_VERIFY, PROVIDER_APPROVE, BILLING_APPROVE, GO)",
  );
  expect(activationText({ provider_id: "openai", owner_verify: true, provider_approve: true, billing_approve: false, go: false })).toBe(
    "present: OWNER_VERIFY, PROVIDER_APPROVE; missing: BILLING_APPROVE, GO",
  );
  expect(activationText(undefined)).toBe(NOT_REPORTED);
  expect(countOf([{ status: "HELD", count: 5 }], "HELD")).toBe("5");
  expect(countOf([{ status: "HELD", count: 5 }], "READY")).toBe(NOT_REPORTED);
});

test("nav: the Lane E benchmark entry resolves; the other lanes' entries are untouched", () => {
  expect(findNav("/benchmark")).toEqual({ group: "Benchmark", entry: { href: "/benchmark", label: "Provider Benchmark", icon: "analytics" } });
  expect(findNav("/creative/qc")?.entry.label).toBe("Creative QC & Output");
  expect(findNav("/providers")?.entry.label).toBe("Provider Readiness");
  const hrefs = NAV_GROUPS.flatMap((g) => g.items.map((i) => i.href).filter(Boolean));
  expect(new Set(hrefs).size).toBe(hrefs.length);
});

test("a piece that was not finished keeps its reason and its words, under the title of the piece that was made", () => {
  const def = { deliverables: [{ deliverable_id: "D09", title: "old title", category: "short", format_key: "faceless_short", platform: "youtube", aspect: "9:16", stages: ["full"] }] };
  const run = { mode: "live", stage: "smoke", deliverables: [{ deliverable_id: "D09", title: "Leverage", status: "BLOCKED", message: "REAL_ASSET_MISSING: artwork", synthetic: false, words: { title: "T", hook: "H", points: [{ heading: "A", text: "B" }], pictures: ["p"] } }] };
  const [r] = deliverableRows(def as never, run as never);
  expect([r.title, r.blocked, r.words?.points[0].text, r.words?.pictures.length]).toEqual(["Leverage", "REAL_ASSET_MISSING: artwork", "B", 1]);
  const [s] = sampleRows({ mode: "live", samples: [{ sample_id: "V1", status: "READY", synthetic: false, assets: [{ sha256: "a".repeat(64), mime_type: "audio/mpeg" }] }] } as never);
  expect(s.preview?.kind).toBe("audio");
});
