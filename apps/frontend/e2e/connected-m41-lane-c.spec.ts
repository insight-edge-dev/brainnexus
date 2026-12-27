/**
 * Mission 41 Lane C (operator-approved beyond RC4): the creative production lab views against a hermetic fixture
 * backend (project "connected-fixtures"). Every /api/** request is answered here; nothing reaches a backend or the
 * network. The fixtures are compact synthetic shapes of the /sandbox/v1/creative/lab contract (never a stored render;
 * preview bytes are a 1x1 PNG), so none of this is backend evidence.
 */
import { expect, test, type Page } from "@playwright/test";
import { baseFixtures } from "./fixtures/connected-backend";

const BRAND = "fx-brand-1";
const T0 = "2026-12-24T09:00:00.000Z";
const T1 = "2026-12-24T09:05:00.000Z";
const RID = "qc-00000000000000a1";
const FINAL = "qc-00000000000000a2";
const HELD = "qc-00000000000000b1";
const BID = "bf-00000000000000c1";
const BT = "bt-00000000000000d1";
const S = (c: string) => c.repeat(64);
// 1x1 transparent PNG
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "base64");

const RUBRIC = [
  ["visual_design", "Visual design", 20],
  ["financial_accuracy", "Factual and financial accuracy", 20],
  ["professional_presentation", "Professional presentation", 15],
  ["originality", "Originality", 15],
  ["brand", "Brand", 10],
  ["readability_storytelling", "Readability and storytelling", 10],
  ["technical_platform", "Technical and platform", 10],
] as const;

function summary(report_id: string, verdict: string, score: number, over: Record<string, unknown> = {}) {
  return { report_id, brief_id: BID, job_id: null, verdict, score, attempts: 0, human_acceptance: "NOT_ACCEPTED", synthetic: true, created_by: "fx-editor", created_at: T0, repair_kind: null, repair_of: null, strategy: null, ...over };
}

function check(check_id: string, criterion: string, passed: boolean, over: Record<string, unknown> = {}) {
  return { check_id, criterion, component: "render", severity: "major", passed, repairable: false, method: "deterministic", target: "", detail: `${check_id} detail`, ...over };
}

function report(report_id: string, verdict: string, score: number, over: Record<string, unknown> = {}) {
  return {
    schema_id: "bn.creative_qc.v1",
    report_id,
    label: "Mission 41 Lane C (operator-approved beyond RC4)",
    tenant_id: "fx-tenant-1",
    brand_id: BRAND,
    brief_id: BID,
    brief_sha256: S("1"),
    batch_id: BT,
    format_key: "social_static",
    production_manifest_sha256: S("2"),
    primary_sha256: S("a"),
    attempt: 0,
    rubric_version: "op16.v1",
    criteria: RUBRIC.map(([key, label, weight]) => ({ key, label, weight, score: key === "technical_platform" ? 0.5 : 1, points: key === "technical_platform" ? 5 : weight, checks: 2, failed: key === "technical_platform" ? 1 : 0 })),
    checks: [
      check("V-FIT", "visual_design", true, { component: "typography" }),
      check("T-SCALE", "technical_platform", false, { repairable: true, detail: "rendered at 1/4 scale: a preview, not deliverable" }),
      check("B-KIT", "brand", false, { severity: "minor", component: "none", detail: "no owner brand kit (PENDING)" }),
      check("F-NUMBERS", "financial_accuracy", true, { component: "calculation" }),
    ],
    score,
    pass_score: 85,
    mandatory_holds: [],
    verdict,
    reasons: [`score ${score}; 1 failing major check(s); component repair planned for 1 check(s)`],
    repairable: ["T-SCALE"],
    advisory: { kind: "mock", provider_id: "mock", synthetic: true, label: "ADVISORY: weight 0", note: "", reservation: null, scores: [{ criterion: "clarity", score: 4, feedback: "fixture feedback" }] },
    output_origin: "synthetic_sandbox",
    synthetic: true,
    human_acceptance: "NOT_ACCEPTED",
    commercial_acceptance: "NOT DECIDED BY CODE: independent human acceptance is a separate step",
    report_sha256: S("3"),
    ...over,
  };
}

const production = {
  label: "Mission 41 Lane C (operator-approved beyond RC4)",
  brief_id: BID,
  format_key: "social_static",
  format_kind: "static",
  synthetic: true,
  publish_status: "BLOCKED",
  approval_effect: "NONE",
  primary_sha256: S("a"),
  artwork: { stand_in: "procedural_svg", style: "abstract_geometric", gateway: { decision: "ALLOW", provider_id: "mock" }, used_in_render: false },
  rights: { publishable: false, records: 8, not_cleared: [] },
  pages: [
    {
      page_id: "u01_1x1",
      unit_id: "u01",
      role: "hook",
      aspect: "1:1",
      frame: [270, 270],
      layout_family: "typographic_poster",
      composition: "offset_diagonal",
      asset_sha256: S("a"),
      layers: { background: S("b"), artwork: S("c"), surface: S("d"), chart: S("e"), typography: S("f") },
      rendered_layers: ["background", "artwork", "surface", "chart", "typography"],
      validation: { verdict: "PASS", violations: [] },
    },
  ],
  assets: [
    { role: "static", asset_sha256: S("a"), mime_type: "image/png", width: 270, height: 270, synthetic: true, unit_id: "u01", aspect: "1:1" },
    { role: "layer:typography", asset_sha256: S("f"), mime_type: "image/png", synthetic: true },
    { role: "manifest", asset_sha256: S("2"), mime_type: "application/json", synthetic: true },
  ],
};

function qcOut(rep: ReturnType<typeof report>, history: ReturnType<typeof summary>[], latest: boolean, repair: Record<string, unknown> | null = null) {
  return {
    label: "Mission 41 Lane C (operator-approved beyond RC4)",
    summary: history.find((h) => h.report_id === rep.report_id),
    qc: rep,
    production,
    repair,
    integrity: "VERIFIED",
    latest_for_brief: latest,
    history,
    publish: "BLOCKED",
    approval_effect: "NONE",
  };
}

const FORMATS = {
  label: "Mission 41 Lane C (operator-approved beyond RC4)",
  formats: [
    { key: "social_static", label: "Static social graphic", kind: "static", platform: "whatsapp", aspects: ["1:1", "4:5", "9:16", "16:9"] },
    { key: "faceless_short", label: "Faceless Short", kind: "video", platform: "youtube", aspects: ["9:16"] },
  ],
  refused: [{ format: "social_static", platform: "instagram", code: "PLATFORM_DISABLED" }],
  topics: [{ key: "inflation", label: "Inflation and savings", calculation: "inflation_erosion", copy_status: "SANDBOX_TEXT_PENDING_COMPLIANCE_REVIEW" }],
  calculations: ["sip_growth", "inflation_erosion"],
  rubric: RUBRIC.map(([key, label, weight]) => ({ key, label, weight })),
  mandatory_overrides: ["authorization", "compliance", "financial_accuracy", "rights"],
  pass_score: 85,
  repair_limits: { max_attempts: 3, budget_units: 30 },
  synthetic: true,
};

const BRANDS = { next_cursor: null, items: [{ brand_id: BRAND, tenant_id: "fx-tenant-1", name: "Fixture Brand One", voice_summary: "fixture voice", memory_item_count: 0, synthetic: true }], synthetic: true };

type Answer = { status?: number; body: unknown };
type Log = { requests: string[]; posts: { path: string; body: unknown; key: string | null }[]; external: string[] };

async function lab(page: Page, routes: (method: string, path: string, body: unknown) => Answer | null): Promise<Log> {
  const log: Log = { requests: [], posts: [], external: [] };
  const base = baseFixtures(); // the console shell's own reads (health, context ...)
  await page.route("**/*", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
      log.external.push(url.href);
      return route.abort();
    }
    if (!url.pathname.startsWith("/api/")) return route.continue();
    const path = url.pathname.replace(/^\/api\/sandbox\//, "");
    log.requests.push(`${req.method()} ${path}${url.search}`);
    if (req.method() === "GET" && /^creative\/assets\/[0-9a-f]{64}\/preview$/.test(path)) return route.fulfill({ status: 200, contentType: "image/png", body: PNG });
    if (req.method() === "GET" && path === "brands") return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(BRANDS) });
    const body = req.method() === "POST" ? JSON.parse(req.postData() ?? "null") : null;
    if (req.method() === "POST") log.posts.push({ path, body, key: req.headers()["idempotency-key"] ?? null });
    const a = routes(req.method(), path, body);
    if (a) return route.fulfill({ status: a.status ?? 200, contentType: "application/json", body: JSON.stringify(a.body) });
    if (req.method() === "GET" && path in base) return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(base[path]) });
    return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "Not Found" }) });
  });
  return log;
}

test("connected /creative/qc: output, rubric, checks and advisory; a pass after repair is pending human review, never accepted", async ({ page }) => {
  const first = summary(RID, "REPAIR_REQUIRED", 95);
  const fin = summary(FINAL, "QC_PASSED_PENDING_HUMAN_REVIEW", 98, { attempts: 1, repair_kind: "attempt", repair_of: RID, strategy: "full_regeneration", created_at: T1 });
  let repaired = false;
  const log = await lab(page, (m, p) => {
    if (m === "GET" && p === "creative/lab/formats") return { body: FORMATS };
    if (m === "GET" && p === "creative/lab/qc") return { body: { label: "x", items: repaired ? [fin, first] : [first], synthetic: true } };
    if (m === "GET" && p === `creative/lab/qc/${RID}`) return { body: qcOut(report(RID, "REPAIR_REQUIRED", 95), repaired ? [first, fin] : [first], !repaired) };
    if (m === "GET" && p === `creative/lab/qc/${FINAL}`) {
      const rep = report(FINAL, "QC_PASSED_PENDING_HUMAN_REVIEW", 98, {
        attempt: 1,
        reasons: ["score 98 >= 85; no failing major check; human acceptance still required"],
        repairable: [],
        checks: [check("T-SCALE", "technical_platform", true), check("B-KIT", "brand", false, { severity: "minor", component: "none" })],
      });
      return {
        body: qcOut(rep, [first, fin], true, {
          kind: "attempt",
          of_report_id: RID,
          attempt: 1,
          strategy: "full_regeneration",
          cost_units: 6,
          reserved_units: 6,
          budget_units: 30,
          actions: [{ component: "render", targets: [], checks: ["T-SCALE"], detail: "render at platform size", cost_units: 6 }],
        }),
      };
    }
    if (m === "POST" && p === `creative/lab/qc/${RID}/repair`) {
      repaired = true;
      const rep = report(FINAL, "QC_PASSED_PENDING_HUMAN_REVIEW", 98, { attempt: 1 });
      return {
        body: {
          label: "x",
          final: qcOut(rep, [first, fin], true),
          attempts: [fin],
          history: [{ attempt: 1, strategy: "full_regeneration", verdict: "QC_PASSED_PENDING_HUMAN_REVIEW" }],
          reserved_units: 6,
          prior_units: 0,
          budget_units: 30,
          attempts_used: 1,
          max_attempts: 3,
          registered_assets: 9,
          publish: "BLOCKED",
          approval_effect: "NONE",
        },
      };
    }
    return null;
  });
  await page.goto("/creative/qc");
  await expect(page.locator("h1")).toContainText("Creative QC & Output");
  const r = page.getByTestId("creative-qc-report");
  await expect(r.getByTestId("creative-qc-verdict")).toHaveAttribute("data-verdict", "REPAIR_REQUIRED");
  await expect(r.getByTestId("creative-qc-acceptance")).toHaveText("Not accepted");
  await expect(r.getByTestId("creative-qc-origin")).toHaveAttribute("data-synthetic", "true");
  await expect(r.getByTestId("creative-qc-holds-none")).toBeVisible();
  // rendered output through the authorized preview route of the brand in scope
  const out = page.getByTestId("creative-qc-output");
  const img = out.locator('[data-testid="creative-asset"][data-role="static"] img');
  await expect(img).toHaveAttribute("src", `/api/sandbox/creative/assets/${S("a")}/preview?brand_id=${BRAND}`);
  await expect(out).toContainText("not used in the render");
  await expect(page.getByTestId("creative-qc-criterion")).toHaveCount(7);
  // a test fixture has no quality for publication: its points judge the layout only
  await expect(page.getByTestId("creative-qc-total")).toHaveText("—");
  await expect(r.getByTestId("creative-qc-score")).toHaveText("not applicable (test fixture, never publishable)");
  const checks = page.getByTestId("creative-qc-check");
  await expect(checks.first()).toContainText("T-SCALE"); // failing major first
  await expect(checks.first()).toHaveAttribute("data-passed", "false");
  await expect(page.getByTestId("creative-qc-advisory")).toContainText("never changes the result");
  await expect(page.getByTestId("creative-qc-advisory")).toContainText("fixture feedback");
  // bounded repair: one POST with an idempotency key; the final report is shown, pending human review
  await page.getByTestId("creative-qc-repair-run").click();
  await expect(page.getByTestId("creative-qc-verdict")).toHaveAttribute("data-verdict", "QC_PASSED_PENDING_HUMAN_REVIEW");
  await expect(page.getByTestId("creative-qc-verdict")).toHaveText("QC passed · pending human review");
  await expect(page.getByTestId("creative-qc-repair-result")).toContainText("Attempts used 1 of 3");
  await expect(page.getByTestId("creative-qc-repair-result")).toContainText("6 / 30 render units");
  await expect(page.getByTestId("creative-qc-repair-entry")).toContainText("full regeneration");
  await expect(page.getByTestId("creative-qc-repair-run")).toBeDisabled(); // a pass is not repaired
  await expect(page.getByTestId("creative-qc-acceptance")).toHaveText("Not accepted");
  expect(log.posts).toHaveLength(1);
  expect(log.posts[0].body).toEqual({ brand_id: BRAND, ai_advisory: true });
  expect(log.posts[0].key).toMatch(/.{8,}/);
  expect(log.requests).toContain(`GET creative/lab/qc?brand_id=${BRAND}&limit=200`);
  expect(log.external).toEqual([]);
});

test("connected /creative/qc: a HELD report shows its mandatory overrides and offers no repair", async ({ page }) => {
  const held = summary(HELD, "HELD", 96);
  const log = await lab(page, (m, p) => {
    if (m === "GET" && p === "creative/lab/formats") return { body: FORMATS };
    if (m === "GET" && p === "creative/lab/qc") return { body: { label: "x", items: [held], synthetic: true } };
    if (m === "GET" && p === `creative/lab/qc/${HELD}`)
      return {
        body: qcOut(
          report(HELD, "HELD", 96, {
            mandatory_holds: [{ category: "FINANCIAL_ACCURACY", check_id: "F-NUMBERS", reason: "18% is not a verified figure" }],
            reasons: ["MANDATORY_OVERRIDE: FINANCIAL_ACCURACY (held regardless of the score 96)"],
            repairable: [],
          }),
          [held],
          true,
        ),
      };
    return null;
  });
  await page.goto(`/creative/qc?report=${HELD}`);
  const holds = page.getByTestId("creative-qc-holds");
  await expect(holds).toContainText("Financial accuracy");
  await expect(page.getByTestId("creative-qc-report")).toContainText("Held whatever the score: financial accuracy");
  await expect(holds.getByTitle("F-NUMBERS")).toBeVisible();
  await expect(holds).toContainText("18% is not a verified figure");
  await expect(page.getByTestId("creative-qc-verdict")).toHaveText("Held");
  await expect(page.getByTestId("creative-qc-repair-run")).toBeDisabled();
  await expect(page.getByTestId("creative-qc-repair")).toContainText("What is held waits for a person");
  expect(log.posts).toEqual([]);
});

test("connected /creative/briefs: a stored brief shows every section; planning a batch posts once", async ({ page }) => {
  const sum = {
    brief_id: BID,
    batch_id: BT,
    slot: 0,
    format_key: "social_static",
    platform: "whatsapp",
    topic_key: "inflation",
    layout_family: "editorial_split",
    brief_sha256: S("1"),
    status: "BRIEF_READY_PENDING_HUMAN_REVIEW",
    approval_effect: "NONE",
    synthetic: true,
    created_by: "fx-editor",
    created_at: T0,
    latest_report_id: null,
    latest_verdict: null,
    latest_score: null,
  };
  const brief = {
    schema_id: "bn.creative_brief.v2",
    brief_id: BID,
    batch_id: BT,
    slot: 0,
    topic: "Inflation and savings",
    topic_key: "inflation",
    format_key: "social_static",
    format_kind: "static",
    platform: "whatsapp",
    audience: { segment: "early savers", description: "salaried savers", knowledge_level: "new", questions: ["What does inflation do to savings?"], language: "en", locale: "IN", source: "sandbox_playbook" },
    messaging: {
      objective: "explain erosion",
      angle: "time",
      hook: "Your savings shrink quietly",
      hook_pattern: "statement",
      key_message: "Inflation lowers what money buys",
      supporting_points: ["Prices rise over time"],
      myth: "Cash is safe",
      fact: "Cash loses buying power",
      takeaway: "Plan for inflation",
      cta: "Save this",
      cta_kind: "save_or_share_soft",
      copy_source: "sandbox_playbook",
      copy_ref: "playbook:inflation",
      copy_status: "SANDBOX_TEXT_PENDING_COMPLIANCE_REVIEW",
    },
    evidence: [{ ref_id: "calc-0000000000000001", kind: "calculation", title: "inflation erosion", synthetic: true, rights_basis: "own calculation", used_for: "figure" }],
    visual: {
      visual_concept: "a shrinking basket",
      art_direction: "calm editorial",
      design: { layout_family: "editorial_split", composition: "left_text", palette_scheme: "brand_light", type_scale: "editorial", artwork_style: "abstract_geometric", motion_language: "calm" },
      layout_label: "Editorial split",
      hero: "headline",
      density: "medium",
      reading_path: "z",
      palette: { scheme: "brand_light", background: "#F7F5F0", ink: "#1A1A1A", primary: "#0B5FFF" },
      typography: { family: "Geist", source: "frontend toolchain", licence: "OFL-1.1", type_scale: "editorial", ratio: 1.25, character: "neutral", hierarchy: [{ role: "headline", weight: 700, line_height: 1.1, max_lines: 3, case: "sentence" }] },
      artwork: { style: "abstract_geometric", subject: "basket", mood: "calm", provider_route: "provider_gateway:mock", stand_in: "procedural_svg", prohibited_imagery: ["currency", "faces"] },
      chart: null,
      primary_aspect: "1:1",
      aspects: ["1:1", "4:5"],
      dna_influence: [],
    },
    restrictions: {
      brand: ["no brand kit: PENDING"],
      platform: {
        platform: "whatsapp",
        base_spec: "whatsapp_static",
        spec_status: "PROPOSED",
        frames: [{ aspect: "1:1", width: 1080, height: 1080, safe_zone: { top_px: 64, bottom_px: 64, left_px: 64, right_px: 64, status: "REGISTRY" } }],
        min_units: 1,
        max_units: 1,
        publish: "BLOCKED: sandbox",
      },
      financial: ["no return promise"],
      prohibited_imagery: ["currency"],
    },
    disclaimers: [{ kind: "finance", text: "Illustrative only.", placement: "footer", status: "SANDBOX_TEXT_PENDING_OWNER_COMPLIANCE_REVIEW" }],
    calculation: { calc_id: "calc-0000000000000001", kind: "inflation_erosion", inputs: { amount: 100000, inflation_pct: 6, years: 20 }, figures: [{ text: "₹31,180", label: "buying power after 20 years" }], assumptions: ["6% a year"], method: "closed form", disclosure: "Illustrative.", disclosure_status: "PENDING", verified: true, market_data: false },
    units: [{ unit_id: "u01", index: 0, role: "hook", layout_family: "editorial_split", composition: "left_text", headline: "Your savings shrink quietly", body: "Inflation lowers what money buys.", points: [], chart: false, presenter: false }],
    claims: [{ claim_id: "c1", statement: "Inflation lowers what money buys", kind: "education", support: ["knowledge:sandbox_playbook:inflation"], status: "NEEDS_HUMAN_REVIEW" }],
    policy: [],
    dna_refs: [],
    design_fingerprint: { layout_family: "editorial_split", palette_scheme: "brand_light" },
    timing: null,
    synthetic: true,
    status: "BRIEF_READY_PENDING_HUMAN_REVIEW",
    approval_effect: "NONE",
    human_review: "REQUIRED",
  };
  const log = await lab(page, (m, p, body) => {
    if (m === "GET" && p === "creative/lab/formats") return { body: FORMATS };
    if (m === "GET" && p === "creative/lab/briefs") return { body: { label: "x", items: [sum], synthetic: true } };
    if (m === "GET" && p === `creative/lab/briefs/${BID}`) return { body: { label: "x", summary: sum, brief, integrity: "VERIFIED", reports: [] } };
    if (m === "POST" && p === "creative/lab/briefs")
      return {
        body: {
          label: "x",
          batch_id: BT,
          seed: (body as { seed: string }).seed,
          briefs: [brief],
          stored: [],
          existing: [BID],
          design_duplicates: [],
          copy_duplicates: [],
          variation: { layout_families: 1 },
          threshold: 0.82,
          research: { requested: true, topics_with_evidence: [], fetch: "none (stored research rows only)" },
          dna: { requested: true, preferred_families: [], refs: [], profiles: [] },
          status: "BRIEF_READY_PENDING_HUMAN_REVIEW",
          approval_effect: "NONE",
          synthetic: true,
        },
      };
    return null;
  });
  await page.goto("/creative/briefs");
  const d = page.getByTestId("creative-brief-detail");
  await expect(d).toHaveAttribute("data-brief", BID);
  await expect(d).toContainText("Your savings shrink quietly");
  for (const s of ["audience", "messaging", "evidence", "visual", "restrictions", "claims", "calculation", "units"]) await expect(page.getByTestId(`creative-brief-${s}`)).toBeVisible();
  await expect(page.getByTestId("creative-brief-restrictions")).toContainText("1:1 1080×1080: safe top 64");
  await expect(page.getByTestId("creative-brief-calculation")).toContainText("₹31,180");
  await expect(page.getByTestId("creative-brief-messaging")).toContainText("Text pending compliance review");
  await expect(page.getByTestId("creative-brief-claims")).toContainText("Text pending owner compliance review");
  for (const width of [360, 390, 415, 1280]) {
    await page.setViewportSize({ width, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${width} px`).toBeLessThanOrEqual(0);
  }
  await expect(page.getByTestId("creative-formats-refused")).toContainText("PLATFORM_DISABLED");
  // the batch planner posts once, with the user's choices only
  const form = page.getByTestId("creative-batch-form");
  await expect(page.getByTestId("creative-batch-submit")).toBeDisabled();
  await form.getByLabel("Batch seed").fill("fx-week-52");
  await form.getByLabel("Item 1 topic").selectOption("inflation");
  await page.getByTestId("creative-batch-submit").click();
  await expect(page.getByTestId("creative-batch-result")).toContainText("0 stored, 1 already stored");
  expect(log.posts).toHaveLength(1);
  expect(log.posts[0].path).toBe("creative/lab/briefs");
  expect(log.posts[0].body).toEqual({ brand_id: BRAND, seed: "fx-week-52", use_research: true, use_dna: true, items: [{ topic: "Inflation and savings", topic_key: "inflation", format_key: "social_static", platform: "whatsapp" }] });
  expect(log.external).toEqual([]);
});

test("connected /creative/dna: read-time status, twelve dimensions, unreported dimensions never invented", async ({ page }) => {
  const dims = ["composition", "hierarchy", "typography", "colour_system", "density", "illustration_style", "thumbnail_pattern", "storytelling", "hooks", "pacing", "editing_pattern", "brand_consistency"];
  const prof = (id: string, status: string) => ({
    profile_id: id,
    reference_id: "research:00000000-0000-0000-0000-000000000001",
    source_id: "00000000-0000-0000-0000-0000000000a1",
    permission_basis: "owner_licence",
    analyzer: "bn.creative_dna.v1",
    insights: { composition: { value: "data_led", status: "recorded", basis: "extracted_data.creative.composition" }, pacing: { value: "fast", status: "derived", basis: "extracted_data.duration_s+scene_count" } },
    text_fingerprint_size: 120,
    provenance: { platform: "manual", observed_on: "2026-12-20", fields_used: ["extracted_data.creative.composition"], stored: "vocabulary values, derived numbers and salted shingle hashes only" },
    analysis_sha256: S("9"),
    synthetic: true,
    created_by: "fx-editor",
    created_at: T0,
    status,
    usable: status === "ACTIVE",
  });
  await lab(page, (m, p) => {
    if (m === "GET" && p === "creative/lab/dna")
      return {
        body: {
          label: "x",
          analyzer: "bn.creative_dna.v1",
          dimensions: dims,
          profiles: [prof("dna-00000000000000e1", "ACTIVE"), prof("dna-00000000000000e2", "SOURCE_REVOKED")],
          active: 1,
          hints: { preferred_families: ["data_hero"], refs: ["dna:dna-00000000000000e1:composition"], notes: ["composition=data_led (recorded, research:x)"], profiles: ["dna-00000000000000e1"] },
          fetch: "none (stored metadata only)",
          synthetic: true,
        },
      };
    return null;
  });
  await page.goto("/creative/dna");
  const profiles = page.getByTestId("creative-dna-profile");
  await expect(profiles).toHaveCount(2);
  await expect(page.locator('[data-testid="creative-dna-profile"][data-status="SOURCE_REVOKED"]')).toContainText("Source revoked");
  await expect(page.getByTestId("creative-dna-hints")).toContainText("data hero");
  await profiles.first().locator("summary").click();
  const rows = profiles.first().getByTestId("creative-dna-insight");
  await expect(rows).toHaveCount(12);
  await expect(profiles.first().locator('[data-testid="creative-dna-insight"][data-status="not reported"]')).toHaveCount(10);
  await expect(profiles.first()).toContainText("120 salted shingle hashes (never text)");
});

test("connected /creative/briefs: stored AI media shows its rights; an approver records one decision with evidence", async ({ page }) => {
  let rights = "UNDECIDED";
  let roles = ["publisher"];
  const asset = () => ({ asset_sha256: S("9"), role: "artwork", mime_type: "image/png", width: 1024, height: 1024, duration_ms: null, label: "art", provider_id: "openai", model_id: null, receipt: "fx-receipt", license_status: "UNKNOWN", rights, rights_uses: rights === "CLEARED" ? ["whatsapp"] : [], rights_expires_at: null, created_at: T0 });
  const log = await lab(page, (m, path) => {
    if (m === "GET" && path === "context") return { body: { ...(baseFixtures().context as object), roles } };
    if (m === "GET" && path === "creative/lab/formats") return { body: FORMATS };
    if (m === "GET" && path === "creative/lab/briefs") return { body: { label: "x", items: [], synthetic: true } };
    if (m === "GET" && path === "creative/lab/provider-media") return { body: { label: "x", items: [asset()] } };
    if (m === "POST" && path === `creative/assets/${S("9")}/rights`) {
      rights = "CLEARED";
      return { body: { asset_sha256: S("9"), source: "provider_generated", synthetic: false, registered_by: "fx-maker", decidable: true, effective: { status: "CLEARED", uses: ["whatsapp"], expires_at: null, reasons: [], sources: [] }, history: [], approval_effect: "NONE" } };
    }
    return null;
  });
  await page.goto("/creative/briefs");
  const item = page.getByTestId("creative-media-rights-item");
  await expect(item).toContainText("Rights not decided");
  await expect(item.getByRole("button", { name: "Decide rights" })).toBeDisabled(); // a publisher may not decide
  await expect(page.getByTestId("creative-media-rights")).toContainText("needs this role: Approver");
  roles = ["sandbox_approver"];
  await page.reload();
  await item.getByRole("button", { name: "Decide rights" }).click();
  const save = page.getByRole("button", { name: "Record decision" });
  await expect(save).toBeDisabled(); // no evidence, platform or reason yet
  await page.getByLabel("Licence record reference").fill("licence:openai-terms");
  await page.getByLabel("Reason").fill("Terms reviewed");
  await expect(save).toBeDisabled();
  await page.getByRole("checkbox", { name: "WhatsApp" }).check();
  await save.click();
  await expect(item).toContainText("Cleared: WhatsApp");
  await expect(page.getByTestId("creative-media-rights")).toContainText("Content approval and publishing are separate steps");
  expect(log.posts).toHaveLength(1);
  expect(log.posts[0].body).toEqual({ brand_id: BRAND, decision: "CLEARED", reason: "Terms reviewed", uses: ["whatsapp"], evidence_ref: "licence:openai-terms" });
  expect(log.posts[0].key).toBeTruthy();
  expect(log.external).toEqual([]);
});
