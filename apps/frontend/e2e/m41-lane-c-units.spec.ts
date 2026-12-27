/**
 * Mission 41 Lane C (operator-approved beyond RC4): pure checks of the creative production lab client and view helpers
 * (src/lib/creative-lab-client.ts) and the offline pages. No test talks to a backend: helper requests go to an injected
 * fetch and page requests are aborted; the fixtures below are minimal synthetic shapes of the backend contract (never a
 * stored render).
 */
import { expect, test } from "@playwright/test";
import {
  artworkText,
  batchBody,
  batchErrors,
  batches,
  budgetText,
  creativeLabApi,
  dnaInsights,
  dnaStatusView,
  formatsFor,
  groupAssets,
  maybe,
  mediaPickProblem,
  orderedChecks,
  originView,
  pageViews,
  productionAssets,
  providerMediaBody,
  repairEntry,
  repairOffered,
  pieceScore,
  scoreText,
  scriptView,
  verdictView,
  videoView,
  type CreativeQcCheck,
} from "../src/lib/creative-lab-client";
import { NOT_REPORTED } from "../src/lib/reported";
import { NAV_GROUPS, findNav } from "../src/lib/nav";

const A = "a".repeat(64);
const B = "b".repeat(64);
const C = "c".repeat(64);
const D = "d".repeat(64);

function recorder(status: number, body: unknown) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const f = (async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init });
    return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  }) as unknown as typeof fetch;
  return { f, calls };
}

test("verdicts: a pass is pending human review (never accepted); unknown or absent verdicts are not invented", () => {
  const pass = verdictView("QC_PASSED_PENDING_HUMAN_REVIEW");
  expect(pass.tone).toBe("ok");
  expect(pass.label).toBe("QC passed · pending human review");
  expect(pass.detail).toContain("A named person still has to accept the piece");
  expect(pass.detail).toContain("cannot be published");
  expect(`${pass.label} ${pass.detail}`.toLowerCase()).not.toContain("accepted.");
  expect(verdictView("REPAIR_REQUIRED").tone).toBe("warn");
  expect(verdictView("HELD").tone).toBe("bad");
  expect(verdictView(null).label).toBe(NOT_REPORTED);
  expect(verdictView(undefined).label).toBe(NOT_REPORTED);
  expect(verdictView("ACCEPTED")).toEqual({ tone: "neutral", label: "ACCEPTED", detail: expect.stringContaining("does not recognise") });
  expect(scoreText(92.456)).toBe("92.5 / 100");
  expect(scoreText(100)).toBe("100 / 100");
  expect(pieceScore(100, false)).toBe("100 / 100");
  expect(pieceScore(100, true)).toBe("not applicable (test fixture, never publishable)");
  expect(scoreText(null)).toBe(NOT_REPORTED);
  expect(scoreText(undefined)).toBe(NOT_REPORTED);
  expect(scoreText(Number.NaN)).toBe(NOT_REPORTED);
});

test("repair is offered only for the latest REPAIR_REQUIRED report", () => {
  expect(repairOffered({ latest_for_brief: true, qc: { verdict: "REPAIR_REQUIRED" } })).toBe(true);
  expect(repairOffered({ latest_for_brief: false, qc: { verdict: "REPAIR_REQUIRED" } })).toBe(false);
  expect(repairOffered({ latest_for_brief: true, qc: { verdict: "HELD" } })).toBe(false);
  expect(repairOffered({ latest_for_brief: true, qc: { verdict: "QC_PASSED_PENDING_HUMAN_REVIEW" } })).toBe(false);
});

test("checks: failing first by severity, then passing, stable within a group", () => {
  const mk = (check_id: string, passed: boolean, severity: CreativeQcCheck["severity"]): CreativeQcCheck => ({
    check_id,
    passed,
    severity,
    component: "typography",
    criterion: "visual_design",
    detail: "",
  });
  const out = orderedChecks([mk("p1", true, "blocker"), mk("m1", false, "minor"), mk("b1", false, "blocker"), mk("j1", false, "major"), mk("m2", false, "minor"), mk("p2", true, "info")]);
  expect(out.map((c) => c.check_id)).toEqual(["b1", "j1", "m1", "m2", "p1", "p2"]);
});

test("origin: only a backend that reports real output on both the report and the production reads as real", () => {
  expect(originView({ synthetic: true, output_origin: "synthetic_sandbox" }, { synthetic: true }).synthetic).toBe(true);
  expect(originView({ synthetic: undefined, output_origin: undefined }, {}).text).toContain(NOT_REPORTED);
  expect(originView({ synthetic: undefined, output_origin: undefined }, {}).synthetic).toBe(true);
  // a report flag alone never makes an output real
  expect(originView({ synthetic: false, output_origin: undefined }, { synthetic: true }).synthetic).toBe(true);
  expect(originView({ synthetic: false, output_origin: "synthetic_sandbox" }, { synthetic: false }).synthetic).toBe(true);
  expect(originView({ synthetic: false, output_origin: undefined }, { synthetic: false }).synthetic).toBe(false);
});

test("production outputs: deduplicated, grouped, malformed hashes dropped; pages carry their layer composition", () => {
  const production = {
    synthetic: true,
    primary_sha256: A,
    assets: [
      { role: "static", asset_sha256: A, mime_type: "image/png", width: 1080, height: 1350, unit_id: "u01", aspect: "4:5" },
      { role: "static", asset_sha256: A, mime_type: "image/png" },
      { role: "layer:typography", asset_sha256: B, mime_type: "image/png" },
      { role: "manifest", asset_sha256: C, mime_type: "application/json" },
      { role: "poster", asset_sha256: D, mime_type: "image/png" },
      { role: "static", asset_sha256: "not-a-hash", mime_type: "image/png" },
      "junk",
    ],
    pages: [
      {
        page_id: "u01_4x5",
        unit_id: "u01",
        role: "hook",
        aspect: "4:5",
        frame: [1080, 1350],
        layout_family: "data_hero",
        asset_sha256: A,
        layers: { background: C, typography: B, chart: "nope" },
        rendered_layers: ["typography"],
        validation: { verdict: "PASS", violations: [] },
      },
    ],
  };
  const assets = productionAssets(production);
  expect(assets.map((a) => `${a.role}:${a.kind}`)).toEqual(["static:image", "layer:typography:image", "manifest:file", "poster:image"]);
  const g = groupAssets(assets);
  expect(g.deliverables.map((a) => a.role)).toEqual(["static"]);
  expect(g.layers.map((a) => a.role)).toEqual(["layer:typography"]);
  expect(g.records.map((a) => a.role)).toEqual(["manifest"]);
  expect(g.supporting.map((a) => a.role)).toEqual(["poster"]);
  const [p] = pageViews(production);
  expect(p.frame).toBe("1080×1350");
  expect(p.layers).toEqual([
    { name: "background", sha: C, rendered: false },
    { name: "typography", sha: B, rendered: true },
  ]);
  expect(p.validation).toBe("PASS");
  expect(pageViews({ pages: [{ page_id: "x" }] })[0]).toMatchObject({ frame: NOT_REPORTED, validation: NOT_REPORTED, layers: [] });
  expect(productionAssets(null)).toEqual([]);
});

test("video and script views read only what the production reports", () => {
  const v = videoView({
    video: {
      primary_sha256: A,
      poster_sha256: B,
      frame: [1080, 1920],
      fps: 30,
      aspect: "9:16",
      duration_ms: 28500,
      validation: { verdict: "PASS", violations: [] },
      cues: 9,
      burned_in_captions: true,
      srt: "1\n00:00:00,000 --> 00:00:02,000\nHi\n",
      audio: { voice: "SYNTHETIC narration guide", music: "SYNTHETIC pad bed", ducked: true, normalized: true, music_gain_db: -12, target: "loudnorm I=-16 LUFS" },
      scenes: [{ scene_id: "s01", role: "hook", rendered_layout: "presenter_card", presenter: true, start_ms: 0, duration_ms: 4000, keyframe_sha256: C }],
      presenter: { provider_id: "mock", synthetic: true },
      repaired_components: ["audio", "subtitle"],
    },
  });
  expect(v).not.toBeNull();
  expect(v?.frame).toBe("1080×1920");
  expect(v?.captions).toEqual({ cues: 9, burnedIn: true, srt: expect.stringContaining("-->") });
  expect(v?.scenes[0]).toMatchObject({ sceneId: "s01", layout: "presenter_card", presenter: true, keyframeSha: C });
  expect(v?.presenter).toEqual({ providerId: "mock", synthetic: true });
  expect(v?.repairedComponents).toEqual(["audio", "subtitle"]);
  const bare = videoView({ video: {} });
  expect(bare).toMatchObject({ frame: NOT_REPORTED, validation: NOT_REPORTED, fps: null, captions: { cues: null, burnedIn: null, srt: null } });
  expect(videoView({})).toBeNull();
  const s = scriptView({ script: { primary_sha256: A, duration_ms: 20000, cues: 5, caption_errors: [], sections: [{ unit_id: "u01", role: "hook", start_ms: 0, on_screen: "Start early", narration: "Why time matters." }] } });
  expect(s?.sections[0]).toEqual({ unitId: "u01", role: "hook", startMs: 0, onScreen: "Start early", narration: "Why time matters." });
  expect(scriptView({})).toBeNull();
});

test("repair records: attempts and limit holds; budgets are never guessed", () => {
  const e = repairEntry({
    kind: "attempt",
    attempt: 1,
    strategy: "component",
    cost_units: 2,
    reserved_units: 2,
    budget_units: 30,
    verdict: "QC_PASSED_PENDING_HUMAN_REVIEW",
    score: 98,
    of_report_id: "qc-0123456789abcdef",
    actions: [{ component: "typography", targets: ["u01_4x5"], checks: ["V-FIT"], detail: "compact type", cost_units: 2 }],
  });
  expect(e).toMatchObject({ kind: "attempt", attempt: 1, strategy: "component", ofReportId: "qc-0123456789abcdef" });
  expect(e?.actions[0]).toEqual({ component: "typography", targets: ["u01_4x5"], checks: ["V-FIT"], detail: "compact type", costUnits: 2 });
  expect(repairEntry({ kind: "final_hold", reason: "REPAIR_ATTEMPTS_EXHAUSTED: x" })).toMatchObject({ kind: "final_hold", reason: "REPAIR_ATTEMPTS_EXHAUSTED: x", actions: [] });
  expect(repairEntry(null)).toBeNull();
  expect(budgetText(6, 30)).toBe("6 / 30 render units");
  expect(budgetText(null, 30)).toBe(NOT_REPORTED);
  expect(budgetText(6, undefined)).toBe(NOT_REPORTED);
});

test("batch form: client limits mirror the contract and the body carries only what the user chose", () => {
  expect(batchErrors("", [{ topic: "SIP compounding basics", topicKey: "sip", formatKey: "carousel", platform: "whatsapp", aspect: "" }])[0]).toContain("seed");
  expect(batchErrors("s", [])).toContain("A batch has 1 to 12 items.");
  expect(batchErrors("s", [{ topic: "ab", topicKey: "", formatKey: "", platform: "youtube", aspect: "" }])).toEqual([
    "Item 1: the topic needs 3 to 120 characters.",
    "Item 1: choose a format.",
  ]);
  expect(batchErrors("s".repeat(81), [{ topic: "Inflation", topicKey: "", formatKey: "social_static", platform: "whatsapp", aspect: "" }])).toContain("The seed is above 80 characters.");
  const body = batchBody(
    "brand-1",
    "  week-52 ",
    [
      { topic: " Inflation and your savings ", topicKey: "inflation", formatKey: "social_static", platform: "whatsapp", aspect: "" },
      { topic: "SIP", topicKey: "", formatKey: "faceless_short", platform: "youtube", aspect: "9:16" },
    ],
    true,
    false,
  );
  expect(body).toEqual({
    brand_id: "brand-1",
    seed: "week-52",
    use_research: true,
    use_dna: false,
    items: [
      { topic: "Inflation and your savings", format_key: "social_static", platform: "whatsapp", topic_key: "inflation" },
      { topic: "SIP", format_key: "faceless_short", platform: "youtube", aspect: "9:16" },
    ],
  });
});

test("formats per platform come from the backend list only; refused pairs are never offered", () => {
  const f = {
    formats: [
      { key: "social_static", label: "Static social graphic", kind: "static", platform: "whatsapp", aspects: ["1:1", "4:5"] },
      { key: "faceless_short", label: "Faceless Short", kind: "video", platform: "youtube", aspects: ["9:16"] },
    ],
  };
  expect(formatsFor(f, "whatsapp")).toEqual([{ key: "social_static", label: "Static social graphic", kind: "static", aspects: ["1:1", "4:5"], artworkLed: false }]);
  expect(formatsFor(f, "instagram")).toEqual([]);
});

test("briefs group by batch in the backend's order", () => {
  const s = (brief_id: string, batch_id: string, slot: number) =>
    ({ brief_id, batch_id, slot, format_key: "f", platform: "p", topic_key: "t", layout_family: "l", brief_sha256: A, status: "s", approval_effect: "NONE", synthetic: true, created_by: "x", created_at: "2026-12-24T10:00:00.000Z" }) as const;
  expect(batches([s("bf-1", "bt-2", 0), s("bf-2", "bt-2", 1), s("bf-3", "bt-1", 0)]).map((g) => [g.batchId, g.briefs.map((b) => b.brief_id)])).toEqual([
    ["bt-2", ["bf-1", "bf-2"]],
    ["bt-1", ["bf-3"]],
  ]);
});

test("Creative DNA: twelve dimensions in library order; absent or not-reported insights read as not reported", () => {
  const dims = ["composition", "hooks", "pacing"];
  const rows = dnaInsights(
    {
      insights: {
        composition: { value: "data_led", status: "recorded", basis: "extracted_data.creative.composition" },
        hooks: { value: "not_reported", status: "not_reported", basis: "not reported" },
      },
    },
    dims,
  );
  expect(rows).toEqual([
    { dimension: "composition", value: "data_led", status: "recorded", basis: "extracted_data.creative.composition" },
    { dimension: "hooks", value: NOT_REPORTED, status: "not_reported", basis: "not reported" },
    { dimension: "pacing", value: NOT_REPORTED, status: NOT_REPORTED, basis: NOT_REPORTED },
  ]);
  expect(dnaStatusView("ACTIVE").tone).toBe("ok");
  expect(dnaStatusView("SOURCE_REVOKED")).toMatchObject({ tone: "bad", detail: expect.stringContaining("no longer informs") });
  expect(dnaStatusView("REFERENCE_REVOKED").tone).toBe("bad");
  expect(dnaStatusView("REFERENCE_UNAVAILABLE").tone).toBe("warn");
  expect(dnaStatusView(undefined).label).toBe(NOT_REPORTED);
});

test("client: brand-scoped paths, idempotency keys, ids validated before any request, wire contract enforced", async () => {
  const ok = recorder(200, { label: "x", items: [], synthetic: true });
  await creativeLabApi.qcList("brand 1", { verdict: "HELD" }, ok.f);
  expect(ok.calls[0].url).toBe("/api/sandbox/creative/lab/qc?brand_id=brand%201&limit=200&verdict=HELD");
  await creativeLabApi.briefs("b", ok.f);
  expect(ok.calls[1].url).toBe("/api/sandbox/creative/lab/briefs?brand_id=b&limit=200");

  const post = recorder(200, { label: "x" });
  await creativeLabApi.repair("b", "qc-0123456789abcdef", "key-1", post.f);
  expect(post.calls[0].url).toBe("/api/sandbox/creative/lab/qc/qc-0123456789abcdef/repair");
  expect(post.calls[0].init?.method).toBe("POST");
  expect((post.calls[0].init?.headers as Record<string, string>)["idempotency-key"]).toBe("key-1");
  expect(JSON.parse(String(post.calls[0].init?.body))).toEqual({ brand_id: "b", ai_advisory: true });
  await creativeLabApi.dnaAnalyze("b", 999, "key-2", post.f);
  expect(JSON.parse(String(post.calls[1].init?.body))).toEqual({ brand_id: "b", limit: 200 });

  // malformed ids never reach the network
  const none = recorder(200, {});
  await expect(creativeLabApi.qc("b", "../../admin", none.f)).rejects.toThrow("Invalid report id");
  await expect(creativeLabApi.brief("b", "bf-XYZ", none.f)).rejects.toThrow("Invalid brief id");
  await expect(creativeLabApi.repair("b", "qc-1", "k", none.f)).rejects.toThrow("Invalid report id");
  await expect(creativeLabApi.produce({ brief_id: "nope" }, "k", none.f)).rejects.toThrow("Invalid brief id");
  await expect(creativeLabApi.qcList("b", { briefId: "x" }, none.f)).rejects.toThrow("Invalid brief id");
  expect(none.calls).toEqual([]);

  // a camelCase key or a non-ms-Z timestamp is a wire violation, never data
  await expect(creativeLabApi.formats(recorder(200, { label: "x", passScore: 85 }).f)).rejects.toThrow("wire contract");
  await expect(creativeLabApi.qcList("b", {}, recorder(200, { items: [{ created_at: "2026-12-24T10:00:00+00:00" }] }).f)).rejects.toThrow("wire contract");
  // backend refusals surface with their codes (e.g. a superseded report or a suspended client)
  await expect(creativeLabApi.repair("b", "qc-0123456789abcdef", "k", recorder(409, { error_code: "REPORT_SUPERSEDED", message: "a newer QC report exists" }).f)).rejects.toThrow(
    "a newer QC report exists",
  );
  await expect(creativeLabApi.dna("b", recorder(403, { error_code: "SCOPE_DENIED", message: "brand not in scope" }).f)).rejects.toMatchObject({ status: 403, errorCode: "SCOPE_DENIED" });
});

test("maybe: nothing to load is not an empty record", async () => {
  expect(await maybe(null)).toEqual({ some: false });
  expect(await maybe(async () => 7)).toEqual({ some: true, d: 7 });
});

test("nav: the lab is one delimited group of five implemented routes", () => {
  const g = NAV_GROUPS.find((x) => x.label === "Creative Production");
  expect(g?.items.map((i) => i.href)).toEqual(["/creative/briefs", "/creative/qc", "/creative/references", "/creative/ratings", "/creative/dna"]);
  expect(g?.items.every((i) => !i.planned)).toBe(true);
  expect(findNav("/creative/qc")?.entry.label).toBe("Creative QC & Output");
});

test("offline: the lab views say they need the backend; no sample output stands in, no backend call", async ({ page }) => {
  const calls: string[] = [];
  for (const glob of ["**/api/sandbox/**", "**/api/auth/**"]) {
    await page.route(glob, (route) => {
      calls.push(route.request().url());
      return route.abort();
    });
  }
  for (const [path, h1] of [
    ["/creative/qc", "Creative QC & Output"],
    ["/creative/briefs", "Creative Briefs"],
    ["/creative/references", "References"],
    ["/creative/ratings", "Rate pieces"],
    ["/creative/dna", "Creative DNA"],
  ]) {
    await page.goto(path);
    await expect(page.locator("h1")).toContainText(h1);
    await expect(page.getByTestId("creative-lab-offline")).toHaveAttribute("data-state", "OFFLINE");
    await expect(page.getByTestId("creative-asset")).toHaveCount(0);
    await expect(page.getByRole("navigation", { name: "Primary" }).locator(`a[href="${path}"]`)).toHaveCount(1);
  }
  expect(calls).toEqual([]);
});

test("provider media (Mission 42): a choice names stored assets only; speech is every scene or none; origin follows the backend", async () => {
  expect(providerMediaBody({ artwork: "", units: { u01: "" } })).toBeUndefined();
  expect(providerMediaBody({ artwork: A, units: { u01: `presenter:${B}`, u02: `narration:${C}` } })).toEqual({
    artwork_sha256: A,
    narration: { u02: C },
    presenter: { u01: B },
  });
  expect(mediaPickProblem({ artwork: "", units: { u01: `narration:${B}` } }, ["u01", "u02"])).toContain("1 of 2");
  expect(mediaPickProblem({ artwork: A, units: {} }, ["u01", "u02"])).toBeNull();
  expect(mediaPickProblem({ artwork: "", units: { u01: `narration:${B}`, u02: `narration:${C}` } }, ["u01", "u02"])).toBeNull();
  const { f, calls } = recorder(200, { label: "x", items: [] });
  await creativeLabApi.providerMedia("brand x", f);
  expect(calls[0].url).toContain("creative/lab/provider-media?brand_id=brand%20x");
  const [real, unsaid] = productionAssets({ assets: [{ role: "static", asset_sha256: A, synthetic: false }, { role: "poster", asset_sha256: B }] });
  expect([real.synthetic, unsaid.synthetic]).toEqual([false, true]);
  expect(artworkText({ artwork: { used_in_render: true, style: "s", gateway: { provider_id: "openai", receipt: "r-1" } } })).toContain("request on record: r-1");
  const row = { topic: "SIP basics", topicKey: "", formatKey: "social_static", platform: "whatsapp", aspect: "" } as const;
  expect(batchBody("b", "s", [{ ...row, artworkLed: true }], true, true).items[0].artwork_led).toBe(true);
  expect("artwork_led" in batchBody("b", "s", [row], true, true).items[0]).toBe(false);
});
