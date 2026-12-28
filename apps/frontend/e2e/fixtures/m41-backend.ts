/**
 * Mission 41 lane A hermetic fixtures for the Content Command Center and the two portals (connected-fixtures
 * project). Shapes follow the backend response models in apps/backend/src/brain_nexus/sandbox/content_router.py
 * (PortalMe, ContentItemList, ContentItemDetail, ContentOverview, PublishedList). Ids use the `fx-` prefix; content
 * ids follow the backend's `pr-<uuid>` form. These are synthetic test fixtures, not evidence of any backend behaviour.
 */
import type { Page } from "@playwright/test";
import { NOT_CHECKED } from "./ai-governance";
import { CTX_ADMIN, CTX_EDITOR, CTX_VIEWER, T, m37Gets } from "./m37-backend";

export const CID = "pr-0b0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a10";
export const CID2 = "pr-1c1f8e5f-69b9-4b6a-8d6f-3a7c3d2a0b21";
export const RUN = "0b0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a10";
export const SLIDE1 = "1".repeat(64);
export const SLIDE2 = "2".repeat(64);
export const AUDIO = "3".repeat(64);
export const HASH = "a".repeat(64);
const T2 = "2026-12-21T10:05:00.000Z";

const STATUSES = [
  ["researching", "Researching"], ["planning", "Planning"], ["generating", "Generating"], ["rendering", "Rendering"],
  ["quality_review", "Quality review"], ["revision_required", "Revision required"], ["awaiting_approval", "Awaiting approval"],
  ["approved", "Approved"], ["scheduled", "Scheduled"], ["publishing", "Publishing"], ["published", "Published"], ["failed", "Failed"],
  ["held", "Held"], ["cancelled", "Cancelled"],
] as const;

export function statusCounts(c: Record<string, number>) {
  return STATUSES.map(([status, label]) => ({ status, label, count: c[status] ?? 0 }));
}

/** The backend's answer about a file or a piece (media/media_status.py). */
export function mediaStatus(over: Record<string, unknown> = {}) {
  return { origin: "TEST_FIXTURE", release: "NOT_APPROVED", reason: "This is a test fixture: it contains a stand-in. It can never be approved for publication.", code: "TEST_FIXTURE_NOT_PUBLISHABLE", rehearsed: false, development_test: false, approved_by: null, approved_at: null, ...over };
}
export const REAL = mediaStatus({ origin: "REAL_AI_GENERATED", reason: "Nobody has approved this version for publication.", code: null });
export const CLEARED = mediaStatus({ origin: "REAL_AI_GENERATED", release: "APPROVED_FOR_PUBLICATION", reason: null, code: null, approved_by: "fx-approver", approved_at: T2 });

type Portal = "editor" | "approver" | "viewer" | "admin";

export function portalMe(kind: Portal) {
  const base = { human: true, notes: ["UX summary only: every endpoint authorizes the principal itself."], operator_tenant_id: "platform-operator", property_id: null };
  if (kind === "admin") {
    return { ...base, actor_id: "fx-admin", brand_id: null, client_role: null, permissions: ["platform.clients.read", "content.read.all_clients"], platform_role: "platform_admin", portal: "super_admin", roles: ["platform_admin"], tenant_id: "platform-operator" };
  }
  if (kind === "viewer") {
    return { ...base, actor_id: "fx-viewer", brand_id: "fx-brand-a", client_role: "client_viewer", permissions: ["content.read"], platform_role: null, portal: "client", roles: ["client_viewer"], tenant_id: "fx-client-a" };
  }
  if (kind === "approver") {
    return { ...base, actor_id: "fx-approver", brand_id: "fx-brand-a", client_role: "approver", permissions: ["content.read", "content.decide"], platform_role: null, portal: "client", roles: ["sandbox_approver", "brand_editor"], tenant_id: "fx-client-a" };
  }
  return { ...base, actor_id: "fx-editor", brand_id: null, client_role: "client_admin", permissions: ["content.read", "content.regenerate"], platform_role: null, portal: "client", roles: ["tenant_admin", "brand_editor", "publisher"], tenant_id: "fx-client-a" };
}

export function summary(over: Record<string, unknown> = {}) {
  return {
    approval_decision: "PENDING", approval_id: "fx-approval-c1", asset_count: 3, automation: null, brand_id: "fx-brand-a", brand_name: "Fixture Brand A",
    client_name: null, content_id: CID, created_at: T, destination: { handle: null, id: "fx-channel-ig", kind: "channel", label: "Instagram channel 1", platform: "instagram", status: "planning" },
    format: "instagram_carousel", format_label: "Instagram carousel", language: "en", providers: null, holds: 0, origin: "manual", platform: "instagram", production_run_id: RUN, property_id: "fx-property-a1",
    published_at: null, real_asset_count: 0, required_action: "An independent approver reviews version 1.", scheduled_at: null, stalled: false,
    status: "awaiting_approval", status_label: "Awaiting approval", status_reason: "Waiting for an independent human approval of version 1.", synthetic: true,
    tenant_id: "fx-client-a", thumbnail_sha256: SLIDE1, media_status: mediaStatus(), publication_progress: null, title: "Budgeting basics (fixture)", topic: "Budgeting basics", updated_at: T2, version: 1, versions_count: 1, ...over,
  };
}

export function list(items: unknown[], over: Record<string, unknown> = {}) {
  return {
    facets: {
      automations: [], languages: [{ id: "en", label: "English" }, { id: "hi", label: "Hindi" }], providers: [], brands: [{ id: "fx-brand-a", label: "Fixture Brand A" }, { id: "fx-brand-b", label: "Fixture Brand B" }], clients: [],
      destinations: [{ id: "fx-channel-ig", label: "Instagram channel 1" }], formats: [{ id: "instagram_carousel", label: "Instagram carousel" }], platforms: [{ id: "instagram", label: "instagram" }],
    },
    items, limit: 25, live_publishing: "OFF", offset: 0, status_counts: statusCounts({ awaiting_approval: items.length }), synthetic: true, total: items.length, truncated: false, ...over,
  };
}

const action = (allowed: boolean, reason: string | null = null) => ({ allowed, reason });
const runAction = (allowed: boolean, reason: string | null, run_id: string | null) => ({ allowed, reason, run_id });

function asset(sha: string, over: Record<string, unknown> = {}) {
  return { duration_ms: null, height: 1080, kind: "image", mime_type: "image/png", previewable: true, role: null, sha256: sha, slide_index: null, stage_key: "render", synthetic: true, media_status: mediaStatus(), version: 1, width: 1080, ...over };
}

function phase(key: string, name: string, status: string, over: Record<string, unknown> = {}) {
  return { duration_ms: 1200, errors: [], events: [], finished_at: T2, key, name, reason: "", stages: [{ duration_ms: 1200, finished_at: T2, index: 1, key, name, reason: "", started_at: T, status }], started_at: T, status, ...over };
}

export function detail(over: Record<string, unknown> = {}) {
  return {
    ...summary(),
    actions: {
      approve: action(true), asset_hash: HASH, content_version: 1, expected_version: 1,
      regenerate: action(false, "Regeneration is offered only when a version needs revision, failed or is held."),
      reject: action(true), request_revision: action(true),
      resume: runAction(false, "Nothing to resume: the run waits for the approval decision.", RUN),
      retry_automation: runAction(false, "Not an automation run.", null),
    },
    approval: {
      approval_id: "fx-approval-c1", approver_id: null, approver_kind: null, asset_hash: HASH, content_version: 1, decision: "PENDING", expires_at: null, note: null,
      requested_at: T, revoked_reason: null, rule: "An independent human approves exactly the reviewed bytes; self-approval is refused.", signoffs: [],
    },
    assets: [asset(SLIDE1, { role: "slide_1", slide_index: 1 }), asset(SLIDE2, { role: "slide_2", slide_index: 2 }), asset(AUDIO, { kind: "audio", mime_type: "audio/wav", role: "voice", height: null, width: null, duration_ms: 9500 })],
    costs: null, costs_visible: false, knowledge_references: 2,
    about: {
      category: null, generation: "simulated", rights: { by_status: [{ files: 2, status: "BLOCKED" }], not_in_library: 1 },
      internal: {
        agents: [{ capability_id: "C-011", capability: "Writes a script", role_id: "R-04", role: "Script writer", status: "NEEDS_REVIEW" }],
        providers: [{ kind: "simulated", model_id: "mock-text-1", origin: "mock", provider_id: "mock", stage: "Script generation", stage_index: 6 }, { kind: "computed", model_id: null, origin: "deterministic", provider_id: null, stage: "Compliance", stage_index: 10 }, { kind: "computed", model_id: null, origin: "deterministic", provider_id: null, stage: "Research (W02/W03)", stage_index: 1 }],
        research: [{ category: null, freshness: "fresh", level: "brand", source: null, source_kind: "document", synthetic: true, title: "Fixture reference", usage: "cited" }],
      },
    },
    links: { automation: null, execution: `/executions/production/${RUN}`, production_run: `/production?run=${RUN}` }, live_publishing: "OFF",
    performance: { note: "Performance needs verified platform analytics.", figures: [], observations: [], reason: "live publishing and analytics are OFF", status: "NOT_REPORTED", synthetic: true, verified_analytics: false },
    publication: { jobs: [], note: "Live publishing is OFF: nothing is published until a verified platform receipt exists.", synthetic_deliveries: 0, verified: [] },
    publication_note: "Nothing is published until a verified platform receipt exists.",
    quality: {
      advisory: true, checks: [{ detail: "2 slides", group: "carousel", key: "slides_present", ok: true, present: true, required: true }, { detail: "", group: null, key: "alt_text", ok: false, present: false, required: false }],
      evaluation_reason: "advisory evaluation only", evaluation_status: "PASS", holds: [], note: "Scores are advisory; the approval decides.", package_complete: true, package_failing: [], package_missing: [],
      scores: [{ criterion: "clarity", score: 0.82 }],
    },
    retry: { attempt: null, automation_run_id: null, automation_status: null, error: null, error_code: null, max_attempts: null, retryable: false },
    revisions: [],
    schedule: null,
    script: {
      alt_texts: ["Slide one alt text"], caption: "Fixture caption", chars: 42, generation_execution_id: "fx-exec-1", metadata_description: null, metadata_title: null,
      payload_sha256: "c".repeat(64), synthetic: true, tags: ["budgeting"], text: "Fixture script: three budgeting rules.", title: "Script", truncated: false, workflow_id: "fx-wf-1",
      measured_link: { code: "NO_PAGE", page: null, text: "The text has no link: no page is registered for it (fixture)." },
    },
    selected_required_action: "An independent approver reviews version 1.", selected_status: "awaiting_approval", selected_status_label: "Awaiting approval",
    selected_status_reason: "Waiting for an independent human approval of version 1.", selected_version: 1,
    timeline: [
      phase("research", "Research", "PASS"),
      phase("generation", "Generation", "PASS"),
      phase("approval", "Approval", "WAITING", { finished_at: null, duration_ms: null, events: [{ at: T2, detail: "fx-approval-c1", kind: "approval_requested" }] }),
      phase("publication", "Publication", "NOT_APPLICABLE", { started_at: null, finished_at: null, duration_ms: null, stages: [], reason: "live publishing is OFF" }),
    ],
    versions: [
      { approval_decision: "PENDING", approval_id: "fx-approval-c1", asset_count: 3, automation_run_id: null, created_at: T, origin: "manual", package_complete: true, payload_sha256: "c".repeat(64), production_run_id: RUN, requested_by: "fx-editor", run_status: "AWAITING_APPROVAL", status: "awaiting_approval", status_label: "Awaiting approval", status_reason: "Waiting for an independent human approval of version 1.", title: "Budgeting basics (fixture)", version: 1 },
    ],
    ...over,
  };
}

const PHASES = [
  ["requested", "Requested"], ["researching", "Researching"], ["planning", "Planning"], ["generating", "Generating"], ["rendering", "Rendering"], ["quality_review", "Quality review"], ["awaiting_approval", "Awaiting approval"],
  ["approved", "Approved"], ["scheduled", "Scheduled"], ["publishing", "Publishing"], ["published", "Published"], ["performance", "Performance"], ["learning", "Learning"],
] as const;

/** The board answer (core/content_items.py board): `at` puts pieces on their steps. */
export function board(at: Record<string, unknown[]>, over: Record<string, unknown> = {}) {
  const n = Object.values(at).reduce((a, v) => a + v.length, 0);
  return {
    archived_count: 0, columns: PHASES.map(([phase, label]) => ({ count: at[phase]?.length ?? 0, items: at[phase] ?? [], label, phase })), facets: list([]).facets,
    ideas: [], ideas_count: 0, live_publishing: "OFF", synthetic: true, total: n, truncated: false, ...over,
  };
}

/** The backend's lifecycle answer (core/content_lifecycle.py) with everything before `current` done. */
export function lifecycle(current = "awaiting_approval", over: Record<string, unknown> = {}) {
  const at = PHASES.findIndex(([k]) => k === current);
  const outputs: Record<string, unknown[]> = {
    generating: [{ assets: [], kind: "script", label: "Script and captions" }], rendering: [{ assets: [SLIDE2], kind: "media", label: "1 file" }],
    quality_review: [{ assets: [], kind: "quality", label: "Quality result" }],
  };
  return {
    content_id: CID, current, current_label: PHASES[at][1], item_id: CID, reason: "fixture reason", request_id: null, required_action: null, status: "awaiting_approval", status_label: "Awaiting approval", stopped: null, stopped_label: null,
    tenant_id: "fx-client-a", version: 1, versions_count: 1,
    phases: PHASES.map(([key, label], i) => ({ finished_at: i < at ? T2 : null, key, label, note: i === at ? "fixture note" : null, outputs: i < at ? (outputs[key] ?? []) : [], started_at: i <= at ? T : null, state: i < at ? "done" : i === at ? "current" : "not_started" })),
    ...over,
  };
}

export function overview(over: Record<string, unknown> = {}) {
  return {
    by_origin: { no_media: 1, own_render: 0, real_ai_generated: 1, test_fixture: 3, unknown: 0, uploaded: 0 }, clients: [], generated_at: T, in_production: 2, items: 5, live_publishing: "OFF", pending_approvals: 1,
    performance: { engagement_rate: null, reason: "no verified platform analytics exist: live publishing and analytics are OFF", reported: false, views: null },
    published_verified: 0, scheduled_next_7_days: 1, status_counts: statusCounts({ researching: 1, generating: 1, awaiting_approval: 1, scheduled: 1, failed: 1 }), synthetic: true, truncated: false, ...over,
  };
}

/** The backend's answer for the start page (core/command_overview.py), seven days. */
export function command(admin: boolean, over: Record<string, unknown> = {}) {
  const brand = (id: string, name: string, tenant: string, client: string, o: Record<string, unknown> = {}) => ({
    brand_id: id, brand_name: name, client_name: client, ended: 5, health: 80, last_change_at: T2, made: 6, manual_by: null, running: 1, stuck: 1, tenant_id: tenant, waiting: 1, ...o,
  });
  const wait = (id: string, status: string, title: string, o: Record<string, unknown> = {}) => ({
    brand_id: "fx-brand-a", brand_name: "Fixture Brand A", client_name: "Fixture Client A", content_id: id, level: status === "failed" ? "high" : "normal", since: T2, status, tenant_id: "fx-client-a", test_fixture: false, title, may_decide: false, ...o,
  });
  const channel = (platform: string, o: Record<string, unknown> = {}) => ({ accounts: 0, active: 0, made: 0, platform, stuck: 0, ...o });
  return {
    brands: [brand("fx-brand-a", "Fixture Brand A", "fx-client-a", "Fixture Client A"), ...(admin ? [brand("fx-brand-c", "Fixture Brand C", "fx-client-b", "Fixture Client B", { ended: 0, health: null, made: 0, manual_by: "fx-operator", running: 0, stuck: 0, waiting: 0 })] : [])],
    brands_total: admin ? 2 : 1, bucket: "day", buckets: Array.from({ length: 7 }, (_, i) => `2026-12-${15 + i}T00:00:00.000Z`),
    channels: [channel("youtube", { accounts: 1, active: 1, made: 2 }), channel("instagram", { accounts: 1, made: 3, stuck: 1 }), channel("x"), channel("whatsapp", { accounts: 1 }), channel("telegram"), channel("google")],
    clients: admin ? 2 : 1, days: 7, decisions: [wait(CID2, "failed", "Holiday opening hours (fixture)"), wait(CID, "awaiting_approval", "Budgeting basics (fixture)", { test_fixture: true })], decisions_total: 2,
    deciding: { may_decide: false, people: admin ? null : 2, roles: ["sandbox_approver", "financial_reviewer"] },
    from: "2026-12-15T00:00:00.000Z", health: { before: 75, ended: 5, good: 4, value: 80 },
    made: { before: 4, series: [1, 0, 2, 0, 1, 1, 1], series_before: [0, 1, 0, 1, 0, 1, 1], test_fixture: 1, value: 6 },
    oldest_waiting_at: T, now: { manual: admin ? 1 : 0, running: 1, scheduled: 1, silent: 0, stuck: 1, waiting: 1 }, reach: { before: null, reason: "No channel is connected that reports its figures; publishing is off.", value: null },
    to: "2026-12-21T12:00:00.000Z", truncated: false, ...over,
  };
}

/** One level of the universe as the backend answers it: the place decides the level. */
export function universe(admin: boolean, search: string) {
  const q = new URLSearchParams(search), client = q.get("tenant_id"), brand = q.get("brand_id"), channel = q.get("channel");
  const part = (kind: string, id: string, name: string | null, o: Record<string, unknown> = {}) => ({ accounts: kind === "channel" ? 0 : null, at: T2, id, kind, made: 0, name, running: 0, status: null, status_label: null, stuck: 0, tenant_id: "fx-client-a", test_fixture: false, waiting: 0, ...o });
  const all = { id: null, kind: "all", name: null }, c = { id: "fx-client-a", kind: "client", name: "Fixture Client A" }, b = { id: "fx-brand-a", kind: "brand", name: "Fixture Brand A" };
  const above = admin ? [all, c] : [c];
  const answer = (level: string, path: unknown[], parts: unknown[]) => ({ days: Number(q.get("days") ?? 7), level, parts, path, total: parts.length, truncated: false });
  if (admin && !client) return answer("client", [all], [part("client", "fx-client-a", "Fixture Client A", { made: 6, running: 1, stuck: 1, waiting: 1 }), part("client", "fx-client-b", "Fixture Client B", { tenant_id: "fx-client-b" })]);
  if (!brand) return answer("brand", above, [part("brand", "fx-brand-a", "Fixture Brand A", { made: 6, running: 1, stuck: 1, waiting: 1 }), part("brand", "fx-brand-2", "Fixture Brand Two")]);
  if (!channel) return answer("channel", [...above, b], [part("channel", "youtube", null, { made: 2, running: 1 }), part("channel", "instagram", null, { accounts: 1, made: 3, stuck: 1, waiting: 1 }), part("channel", "telegram", null)]);
  return answer("piece", [...above, b, { id: channel, kind: "channel", name: null }], [part("piece", CID, "Budgeting basics (fixture)", { status: "awaiting_approval", status_label: "Awaiting approval", test_fixture: true, waiting: 1 })]);
}

export function activity(over: Record<string, unknown> = {}) {
  const entry = (seq: number, action: string, o: Record<string, unknown> = {}) => ({ action, actor_id: "fx-editor", actor_name: null, at: T2, brand_id: "fx-brand-a", client_name: "Fixture Client A", seq, subject: null, tenant_id: "fx-client-a", ...o });
  return { days: 7, items: [entry(3, "content.approved", { actor_id: "fx-approver", subject: CID }), entry(2, "content_request.created", { actor_name: "Fixture Editor" }), entry(1, "automation.run.started", { actor_id: "fx-worker" })], people: [{ actor_id: "fx-approver", name: null }, { actor_id: "fx-editor", name: "Fixture Editor" }, { actor_id: "fx-worker", name: null }], total: 3, ...over };
}

export const ADMIN_CLIENTS = [
  { awaiting_approval: 1, failed: 0, held: 0, items: 3, name: "Fixture Client A", pending_approvals: 1, published: 0, revision_required: 0, scheduled: 1, tenant_id: "fx-client-a" },
  { awaiting_approval: 0, failed: 1, held: 1, items: 2, name: "Fixture Client B", pending_approvals: 0, published: 0, revision_required: 0, scheduled: 0, tenant_id: "fx-client-b" },
];

export function published(over: Record<string, unknown> = {}) {
  return {
    explanation: "Live publishing is switched off, so no platform has published anything and none can have confirmed it. A planned time is a plan, not a publication.",
    items: [], limit: 25, live_publishing: "OFF", not_publications: { prepared_schedules: 2, synthetic_deliveries: 1, synthetic_receipts: 1, private_uploads: 0 }, offset: 0,
    rule: "a non-synthetic job in state PUBLISHED with a platform reference and a receipt", total: 0, ...over,
  };
}

export function m41Gets(kind: Portal, over: Record<string, unknown> = {}): Record<string, unknown> {
  const ctx = kind === "admin" ? CTX_ADMIN : kind === "viewer" ? CTX_VIEWER : CTX_EDITOR;
  return {
    ...m37Gets(ctx),
    "portal/me": portalMe(kind),
    "command-overview": command(kind === "admin", kind === "approver" ? { deciding: { may_decide: true, people: 2, roles: ["sandbox_approver", "financial_reviewer"] } } : kind === "viewer" ? { deciding: { may_decide: false, people: null, roles: ["sandbox_approver", "financial_reviewer"] } } : {}),
    activity: activity(),
    "me/profile": {
      actor_id: portalMe(kind).actor_id, brands: [{ brand_id: "fx-brand-a", name: "Fixture Brand A" }], client_name: "Fixture Client A", every_brand: kind !== "viewer",
      ...(kind === "admin" || kind === "viewer"
        ? { display_name: null, may_rename: false, reason: "Your account is not in the team list of a client, so no name is kept for it.", version: null }
        : { display_name: "Fixture Editor", may_rename: true, reason: null, version: 3 }),
    },
    "content/overview": overview(kind === "admin" ? { clients: ADMIN_CLIENTS } : {}),
    "content/items": list([summary({ may_decide: kind === "approver" })]),
    "content/board": board({ awaiting_approval: [summary()] }),
    [`content/items/${CID}`]: detail(),
    [`content/lifecycle/${CID}`]: lifecycle(),
    [`ai-review/pieces/${RUN}`]: NOT_CHECKED(RUN),
    "content/requests": { can_accept_with_automation: false, can_submit: kind !== "viewer" && kind !== "admin", items: [], limit: 5, offset: 0, state_counts: [], total: 0 },
    "content/published": published(),
    "client-spending": { tenant_id: "fx-client-a", open: false, closed_because: { code: "CLIENT_SPENDING_OFF", provider_id: null, detail: "real AI content for clients is switched off on this installation", who: "the operator" }, may_approve: false, code_needed: true, command: null, budgets: [], standing: [], runs: [], automations: [], owner_limits: { by_provider: { openai: 0, elevenlabs: 0, heygen: 0 }, total_microcredits: 0, note: "" } },
    ...over,
  };
}

/** A 1×1 PNG for every media preview/download (registered after installM37, so it takes precedence). */
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAwS2OUAAAAABJRU5ErkJggg==", "base64");
/** 0.1 s of silence: a real WAV, so that the player loads it. */
const WAV = (() => {
  const b = Buffer.alloc(44 + 1600);
  b.write("RIFF", 0);
  b.writeUInt32LE(36 + 1600, 4);
  b.write("WAVEfmt ", 8);
  b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22);
  b.writeUInt32LE(8000, 24);
  b.writeUInt32LE(16000, 28);
  b.writeUInt16LE(2, 32);
  b.writeUInt16LE(16, 34);
  b.write("data", 36);
  b.writeUInt32LE(1600, 40);
  return b;
})();
export async function serveMedia(page: Page): Promise<string[]> {
  const seen: string[] = [];
  await page.route("**/api/sandbox/content/items/*/media/**", (route) => {
    seen.push(new URL(route.request().url()).pathname + new URL(route.request().url()).search);
    if (route.request().url().includes(AUDIO)) return route.fulfill({ status: 200, contentType: "audio/wav", body: WAV });
    return route.fulfill({ status: 200, contentType: "image/png", body: PNG });
  });
  return seen;
}
