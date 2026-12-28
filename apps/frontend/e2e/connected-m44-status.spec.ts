/**
 * Mission 44 (owner requirement, beyond RC4): the three statuses TEST FIXTURE, REAL AI GENERATED and APPROVED FOR
 * PUBLICATION are shown by the same badge on every kind of page, from the backend's own answer, against the hermetic
 * fixture backend. How the backend decides is proved by test_m44_media_status*.
 */
import { expect, test, type Locator } from "@playwright/test";
import { CID, CID2, CLEARED, detail, list, m41Gets, mediaStatus, REAL, serveMedia, SLIDE1, summary } from "./fixtures/m41-backend";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_EDITOR, installM37, m37Gets, type Call } from "./fixtures/m37-backend";

const T = "2026-12-21T10:00:00.000Z";
const RUN = "0f8b7c1e-1111-4222-8333-444455556666";
const CID3 = `pr-${RUN}`;
const q = (c: Call) => new URLSearchParams(c.search);
const badge = (at: Locator, corner = false) => at.getByTestId(corner ? "media-badge-corner" : "media-badge").first();

async function says(at: Locator, origin: string, release = "NOT_APPROVED") {
  await expect(at).toHaveAttribute("data-origin", origin);
  await expect(at).toHaveAttribute("data-release", release);
}

test("content list and home: every card has its status, both filters ask the backend, fixtures are counted as such", async ({ page }) => {
  const items = [
    summary(),
    summary({ content_id: CID2, title: "Real piece", media_status: REAL }),
    summary({ content_id: CID3, title: "Cleared piece", status: "approved", status_label: "Approved", media_status: CLEARED }),
  ];
  const log = await installM37(page, m41Gets("editor", { "content/items": list(items) }));
  await serveMedia(page);
  await page.goto("/content");
  const row = (id: string) => page.locator(`[data-testid=content-row][data-content-id="${id}"]`);
  await says(badge(row(CID)), "TEST_FIXTURE");
  await expect(badge(row(CID))).toContainText("TEST FIXTURE");
  await expect(row(CID).getByTestId("content-row-status")).toHaveText("REVIEW REQUIRED"); // its place in the workflow is a badge of its own
  await expect(row(CID3).getByTestId("content-row-status")).toHaveText("APPROVED");
  await says(badge(row(CID2)), "REAL_AI_GENERATED");
  await expect(badge(row(CID2))).toContainText("REAL AI GENERATED");
  await says(badge(row(CID3)), "REAL_AI_GENERATED", "APPROVED_FOR_PUBLICATION");
  await expect(badge(row(CID3))).toContainText(/APPROVED FOR PUBLICATION by fx-approver, .*2026/);
  await expect(page.getByTestId("content-kpi-items")).toContainText("1 real AI · 3 TEST FIXTURE · 1 without media");
  await page.getByTestId("content-more-filters").locator("summary").click();
  await page.getByTestId("content-filter-origin").selectOption("REAL_AI_GENERATED");
  await page.getByTestId("content-filter-release").selectOption("APPROVED_FOR_PUBLICATION");
  await expect.poll(() => log.calls.filter((c) => c.path === "content/items").map((c) => `${q(c).get("origin")}/${q(c).get("release")}`).at(-1)).toBe("REAL_AI_GENERATED/APPROVED_FOR_PUBLICATION");
  await page.goto("/");
  await expect(page.getByTestId("figure-made")).toContainText("1 is a test piece");
});

test("the player and the full view carry the badge over the picture, and a fixture can only be approved in the rehearsal", async ({ page }) => {
  const log = await installM37(page, m41Gets("approver"));
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await says(badge(page.getByTestId("content-preview"), true), "TEST_FIXTURE");
  await page.getByTestId("content-preview-image").click();
  await says(badge(page.getByTestId("lightbox"), true), "TEST_FIXTURE");
  await page.getByTestId("lightbox-close").click();
  await page.getByTestId("content-action-approve-button").click();
  await expect(page.getByTestId("content-approve-rehearsal")).toBeChecked();
  await expect(page.getByTestId("content-approve-publication")).toBeDisabled();
  await expect(page.getByTestId("content-approve-publication-why")).toContainText("can never be approved for publication");
  expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
});

test("a real piece: the person chooses what the approval means and the choice is what is sent", async ({ page }) => {
  const d = detail({ media_status: REAL });
  const real = { ...d, assets: (d.assets as Record<string, unknown>[]).map((a) => ({ ...a, synthetic: false, media_status: REAL })) };
  // Mission 45: such an approval is about exactly the passport shown here, and each open check is confirmed by name first
  const passport = {
    approval: null, can_record: false, changed: [], components: [], content_id: CID, finished: true, history: [], is_recorded: false, offers: [], passport_sha256: "b".repeat(64), publications: [], recorded_version: null, why_not: null,
    checks: [{ key: "facts", label: "Facts", reasons: [], state: "pass" }, { key: "rights", label: "Rights", reasons: ["The picture may be used until March."], state: "open" }],
  };
  const log = await installM37(page, m41Gets("approver", { [`content/items/${CID}`]: real, [`content/items/${CID}/passport`]: passport }), (c) =>
    c.path === `content/items/${CID}/approve` ? { body: { content_id: CID, action: "approve", outcome: "GO", approval_decision: "GO", new_version: null, production_run_id: null, item: { ...real, media_status: CLEARED } } } : undefined,
  );
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await says(badge(page.getByTestId("content-preview"), true), "REAL_AI_GENERATED");
  await page.getByTestId("content-action-approve-button").click();
  await expect(page.getByTestId("content-approve-rehearsal")).toBeChecked(); // never preselected for publication
  await page.getByTestId("content-approve-publication").check();
  const send = page.getByRole("dialog").getByRole("button", { name: /^approve/i });
  await expect(page.getByTestId("approval-checks")).toContainText("until March");
  await expect(send).toBeDisabled();
  await page.getByTestId("approval-check-rights").check();
  await send.click();
  await expect.poll(() => log.calls.find((c) => c.method === "POST")?.body).toMatchObject({ for_publication: true, passport_sha256: "b".repeat(64), confirmed_checks: ["rights"] });
});

test("without an account of their own a person approves a real piece in the rehearsal only, and reads why before the click", async ({ page }) => {
  const d = detail({ media_status: REAL });
  const real = { ...d, actions: { ...(d.actions as object), why_not_publish: "NO_ACCOUNT" } };
  const log = await installM37(page, m41Gets("approver", { [`content/items/${CID}`]: real }), (c) =>
    c.path === `content/items/${CID}/approve` ? { body: { content_id: CID, action: "approve", outcome: "GO", approval_decision: "GO", new_version: null, production_run_id: null, item: real } } : undefined,
  );
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await expect(page.getByTestId("content-action-reject-button")).toBeEnabled();
  await page.getByTestId("content-action-approve-button").click();
  await expect(page.getByTestId("content-approve-publication")).toBeDisabled();
  await expect(page.getByTestId("content-approve-publication-why")).toHaveText("Approving this for publication needs a person signed in with an account of their own.");
  await page.getByRole("dialog").getByRole("button", { name: /^approve/i }).click();
  await expect.poll(() => log.calls.find((c) => c.method === "POST")?.body).toMatchObject({ for_publication: false });
});

test("approvals and the published list: a rehearsal is named so and never reads as cleared", async ({ page }) => {
  const base = baseFixtures().approvals as { items: Record<string, unknown>[] };
  const about = (media_status: unknown) => ({ content_id: CID, execution: null, format_label: "Carousel", media_status, status_label: null, thumbnail_sha256: SLIDE1, words: null, workflow: null });
  const items = [
    { ...base.items[0], brand_id: "fx-brand-a", brand_name: "Corner Bakery", property_id: "fx-prop-a", property_name: "Main street shop", group: "content", about: about(REAL) },
    { ...base.items[1], group: "content", about: about(mediaStatus({ rehearsed: true })) },
    { ...base.items[1], approval_id: "fx-approval-0003", approver_kind: "HUMAN_PUBLICATION", group: "content", about: about(CLEARED) },
  ];
  await installM37(page, {
    ...m41Gets("editor"),
    approvals: { ...base, items, next_cursor: null, counts: null },
    "content/published": {
      explanation: "fixture", items: [{ account_id: "fx-acc", approval_id: "fx-approval-0003", asset_sha256: SLIDE1, brand_id: "fx-brand-a", format: "short_video", job_id: "fx-job", media_status: CLEARED, platform: "youtube", platform_ref: "fx-ref", published_at: T, tenant_id: "fx-client-a" }],
      limit: 25, live_publishing: "OFF", not_publications: { prepared_schedules: 0, synthetic_deliveries: 0, synthetic_receipts: 0 }, offset: 0, rule: "fixture", total: 1,
    },
  });
  await serveMedia(page);
  await page.goto("/approvals");
  await page.getByTestId("approvals-tab-all").click();
  const rows = page.getByTestId("approval-row");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toContainText("Corner Bakery"); // the name of the brand, not its id
  await expect(rows.nth(0)).not.toContainText("fx-brand-a");
  await says(badge(rows.nth(0)), "REAL_AI_GENERATED");
  await says(badge(rows.nth(1)), "TEST_FIXTURE");
  await expect(rows.nth(1)).toContainText("Approved in the rehearsal");
  await expect(rows.nth(1)).not.toContainText("APPROVED FOR PUBLICATION");
  await says(badge(rows.nth(2)), "REAL_AI_GENERATED", "APPROVED_FOR_PUBLICATION");
  await page.goto("/content/published");
  await says(badge(page.getByTestId("published-row")), "REAL_AI_GENERATED", "APPROVED_FOR_PUBLICATION");
});

test("approvals: approved news says until when it is true, and stays in the order of the server", async ({ page }) => {
  const base = baseFixtures().approvals as { items: Record<string, unknown>[] };
  const at = (hours: number) => new Date(Date.now() + hours * 3_600_000).toISOString();
  const items = [
    { ...base.items[0], approval_id: "fx-urgent", display_title: "The exchange is closed on Monday", urgent_until: at(3) },
    { ...base.items[0], approval_id: "fx-over", display_title: "Yesterday's news", urgent_until: at(-3) },
    { ...base.items[0], approval_id: "fx-plain", display_title: "Three budgeting rules", urgent_until: null },
  ];
  await installM37(page, { ...m41Gets("editor"), approvals: { ...base, items, next_cursor: null, counts: null } });
  await page.goto("/approvals");
  const rows = page.getByTestId("approval-row");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0).getByTestId("approval-urgent")).toContainText("Urgent, true until");
  await expect(rows.nth(1).getByTestId("approval-urgent")).toContainText("Its news ran out on");
  await expect(rows.nth(2).getByTestId("approval-urgent")).toHaveCount(0);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/approvals-urgent-${width}.png`, fullPage: true });
  }
});

test("approvals: a draft of the Content Studio stands under its own title, two of one kind can be told apart", async ({ page }) => {
  const base = baseFixtures().approvals as { items: Record<string, unknown>[] };
  const drafts = [["fx-draft-1", "A checklist for the first loaf"], ["fx-draft-2", "Why the dough rests"]];
  const items = drafts.map(([approval_id, display_title]) => ({ ...base.items[0], approval_id, display_title, group: "draft" }));
  const lines = drafts.map(([approval_id, subject]) => ({
    approval_id, subject, brand_id: "fx-brand-a", channel_id: "fx-ch", created_at: T, engine: "central_brain", format: "text_post", platform: "whatsapp", property_id: null, request_id: `r-${approval_id}`, status: "waiting_approval", synthetic: true,
  }));
  await installM37(page, { ...m41Gets("editor"), approvals: { ...base, items, next_cursor: null, counts: null }, "content-requests": { items: lines, next_cursor: null, synthetic: true, total: 2 } });
  await page.goto("/approvals");
  await expect(page.getByTestId("approval-title")).toHaveText(drafts.map(([, title]) => title));
  await expect(page.getByTestId("approval-row").first()).toContainText("WhatsApp text post");
});

test("media library: badge on every file, download name, both filters", async ({ page }) => {
  const asset = (sha: string, media_status: unknown) => ({
    asset_id: `fx-${sha.slice(0, 4)}`, asset_role: "final_video", brand_id: "fx-brand-a", byte_size: 1024, content: null, created_at: T, duration_ms: null, expired_by_date: false, expires_at: T, final_deliverable: true, height: 1080,
    in_use: false, in_use_reason: null, kind: "image", label: "Fixture file", license_status: "OWNED", made_for: null, media_status, mime_type: "image/png", on_hold: false, registered_by: "x", retention_days: 30, rights_status: "CLEARED",
    sha256: sha, source: "GENERATED", state: "ACTIVE", synthetic: false, tier: "WORKING", upload: null, width: 1080,
  });
  const size = { files: 2, bytes: 2048 };
  const log = await installM37(page, {
    ...m37Gets(CTX_EDITOR),
    "media/library": { items: [asset("a".repeat(64), mediaStatus()), asset("b".repeat(64), REAL)], total: 2, limit: 24, offset: 0 },
    "media/library/usage": { brands: [], managed: size, tenant_id: "fx-client-a", total: size, working: size },
  });
  await page.goto("/media/library");
  const rows = page.getByTestId("library-row");
  await expect(rows).toHaveCount(2);
  await says(badge(rows.nth(0)), "TEST_FIXTURE");
  await says(badge(rows.nth(1)), "REAL_AI_GENERATED");
  await page.getByTestId("library-filter-origin").selectOption("TEST_FIXTURE");
  await page.getByTestId("library-filter-release").selectOption("NOT_APPROVED");
  await expect.poll(() => log.calls.filter((c) => c.path === "media/library").map((c) => `${q(c).get("origin")}/${q(c).get("release")}`).at(-1)).toBe("TEST_FIXTURE/NOT_APPROVED");
});

test("calendar: an entry with files shows what they are", async ({ page }) => {
  const day = new Date().toISOString().slice(0, 10);
  const entry = {
    angle: null, approval_id: null, brand_id: "fx-brand-1", category: "education", channel_id: "fx-ch", content_execution_id: null, created_at: T, created_by: "x", decision_sha256: null, entry_id: "fx-entry-1", financial: false,
    format: "text_post", knowledge_item_ids: [], language: null, last_error: null, media_status: mediaStatus({ rehearsed: true }), plan_approval_id: null, planned_date: day, platform: "whatsapp", priority: 1, property_id: null,
    schedule_execution_id: null, scheduled_at_utc: null, slot_local: "09:00", source: "manual", source_execution_id: null, status: "PLANNED", synthetic: true, test_run: false, timezone: "UTC", topic: "Fixture topic",
    topic_key: "fixture", trend_origin: false, updated_at: T, version: 1, workflow_id: "W12",
  };
  await installM37(page, { ...m37Gets(CTX_EDITOR), brands: baseFixtures().brands }, (c) => {
    if (c.method !== "GET" || !c.path.startsWith("calendar/")) return undefined;
    if (c.path === "calendar/active-times") return { body: { items: [] } };
    if (c.path === "calendar/entries") return { body: { items: [entry], counts: { planned: 1 }, next_cursor: null, synthetic: true } };
    if (c.path === "calendar/entries/fx-entry-1") return { body: { entry, events: [], schedules: [], synthetic: true } };
    return { body: { items: [{ channel_id: "fx-ch", brand_id: "fx-brand-1", platform: "whatsapp", label: "Fixture channel", posts_per_day: 1, timezone: "UTC", slots: ["09:00"], min_gap_minutes: 60, active: true, version: 1, updated_at: T, synthetic: true }], synthetic: true } };
  });
  await page.goto("/calendar");
  await says(badge(page.getByTestId("calendar-entry")), "TEST_FIXTURE");
  await page.getByTestId("calendar-entry").click();
  await says(badge(page.getByTestId("calendar-detail")), "TEST_FIXTURE");
  await expect(page.getByTestId("calendar-detail")).toContainText("Approved in the rehearsal");
});

test("execution: the run and its files carry the same badge", async ({ page }) => {
  const node = { assets: 1, attempts: 1, child: null, cost_microcredits: null, duration_ms: 10, finished_at: T, group: null, id: "image_generation", kind: "stage", label: "Pictures", made_with: null, origin: "real", position: null, preview_sha256: SLIDE1, reason: null, started_at: T, state: "completed", sub: null };
  const graph = {
    attempt: 1, automation_id: null, brand_id: "fx-brand-a", client_view: false, content_id: CID, correlation_id: null, costs_visible: false, created_at: T, current: [], duration_ms: 10, edges: [], error_code: null,
    files: [{ sha256: SLIDE1, mime_type: "image/png", role: "slide_1", synthetic: false, in_content: true, media_status: REAL, stage: "image_generation" }],
    id: RUN, kind: "production", media_status: REAL, moving: false, next: [], nodes: [node], origin: "real_provider", parent: null, production_run_id: RUN, revision: "r1", stalled: false, started_by: null, state: "completed",
    tenant_id: "fx-client-a", test_run: false, timeline: [], title: "Fixture run", totals: null, updated_at: T, workflow: null,
  };
  await installM37(page, { ...m41Gets("editor"), [`executions/production/${RUN}/graph`]: graph });
  await serveMedia(page);
  await page.goto(`/executions/production/${RUN}`);
  await says(badge(page.getByTestId("execution")), "REAL_AI_GENERATED");
  await expect(badge(page.getByTestId("execution"))).toContainText("Not approved for publication");
  const when = page.getByTestId("execution-when"); // below the badge, the date in one piece
  await expect(when).toContainText(/^started \d/);
  const [w, b] = [await when.boundingBox(), await badge(page.getByTestId("execution")).boundingBox()];
  expect(w!.height).toBeLessThan(30);
  expect(w!.y).toBeGreaterThanOrEqual(b!.y + b!.height - 1);
});

test("benchmark: samples and finished pieces show the backend's status, and without one nothing reads as real", async ({ page }) => {
  const [A, B] = ["a".repeat(64), "b".repeat(64)];
  const run = {
    approval_effect: "NONE", asset_statuses: [{ sha256: A, media_status: REAL }], brand_id: "fx-brand-a", created_at: T, definition_sha256: null, definition_version: "1", deliverables: [], failure: null, human_acceptance: "PENDING", label: "fixture",
    mode: "live", plan: {}, property_id: null, publish: "BLOCKED", requested_by: "x", result: {}, run_id: RUN, stage: "smoke", status: "COMPLETED", synthetic: false, tenant_id: "fx-client-a", updated_at: T,
    samples: [
      { sample_id: "L1", op: "artwork_image", provider_id: "openai", status: "SUCCEEDED", synthetic: false, primary_sha256: A, assets: [{ role: "artwork", sha256: A, mime_type: "image/png" }] },
      { sample_id: "L2", op: "artwork_image", provider_id: "mock", status: "SUCCEEDED", synthetic: true, primary_sha256: B, assets: [{ role: "artwork", sha256: B, mime_type: "image/png" }] },
    ],
  };
  await installM37(page, {
    ...m37Gets(CTX_EDITOR), brands: baseFixtures().brands,
    "benchmark/definition": { composed_script: {}, deliverables: [], niche: {}, orders: [], rules: [], samples: [], stages: [] },
    "benchmark/plan": { brand_id: null, by_provider: [], conflicts: [], fits: true, label: "fixture", left_out: [], lines: [], live_command: null, max_usd: null, media_store: "local", mode: "live", pending_owner: [], providers: {}, stage: "smoke", stage_maximum: "PENDING_OWNER", store_uploads: null, synthetic: true },
    "benchmark/runs": { items: [{ brand_id: "fx-brand-a", completed: 0, created_at: T, deliverables: 0, mode: "live", run_id: RUN, stage: "smoke", status: "COMPLETED", synthetic: false, updated_at: T }], label: "fixture", synthetic: true },
    [`benchmark/runs/${RUN}`]: run,
  });
  await page.goto("/benchmark");
  await says(badge(page.locator('[data-testid=benchmark-sample-row][data-sample="L1"]')), "REAL_AI_GENERATED");
  await says(badge(page.locator('[data-testid=benchmark-sample-row][data-sample="L2"]')), "TEST_FIXTURE");
});

test("the list is filtered by language and, for operators only, by what a piece was made with", async ({ page }) => {
  const l = list([summary()]);
  const sent = (calls: { path: string; search: string }[], k: string) => calls.filter((c) => c.path === "content/items").map((c) => new URLSearchParams(c.search).get(k)).at(-1);
  const log = await installM37(page, m41Gets("admin", { "content/items": { ...l, facets: { ...l.facets, providers: [{ id: "elevenlabs", label: "elevenlabs" }] } } }));
  await page.goto("/content");
  await page.getByTestId("content-more-filters").locator("summary").click();
  await page.getByTestId("content-filter-language").selectOption({ label: "Hindi" });
  await expect.poll(() => sent(log.calls, "language")).toBe("hi");
  await page.getByTestId("content-filter-provider").selectOption("elevenlabs");
  await expect.poll(() => sent(log.calls, "provider")).toBe("elevenlabs");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, m41Gets("viewer")); // the backend names no provider to a client: there is no such filter
  await page.goto("/content");
  await page.getByTestId("content-more-filters").locator("summary").click();
  await expect(page.getByTestId("content-filter-language")).toBeVisible();
  await expect(page.getByTestId("content-filter-provider")).toHaveCount(0);
});
