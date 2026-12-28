/**
 * Hermetic fixtures for the Mission 39 lane G specs (connected-fixtures project), on top of the Mission 37/38 ones.
 * Shapes follow the generated contract (publishing engine, YouTube, invitations) and, for the routes the contract
 * leaves untyped ({}), apps/backend/src/brain_nexus/sandbox/access_router.py and core/team.py. Two deliberate
 * backend wire quirks are reproduced so the narrow client exemptions are exercised: YouTube readiness `credentials`
 * keyed by environment-variable names, and sign-off timestamps with microseconds. WhatsApp shapes follow
 * sandbox/whatsapp_router.py + publishing/whatsapp/store.py (responses untyped in the contract). Synthetic test data
 * only; never backend evidence.
 */
import { T, account } from "./m37-backend";
import { m38Gets } from "./m38-backend";

export const U = "https://www.googleapis.com/auth/";
const SHA_A = "a".repeat(64);
const SHA_B = "d".repeat(64);

export function ytConn(accountId: string, over: Record<string, unknown> = {}) {
  return {
    connection_id: `fx-conn-${accountId}`,
    account_id: accountId,
    brand_id: "fx-brand-a",
    youtube_channel_id: "UCfixture000000000000001",
    channel_title: "Fixture Channel",
    status: "connected",
    granted_scopes: [`${U}youtube.upload`, `${U}youtube.readonly`, `${U}yt-analytics.readonly`],
    access_expires_at: "2026-12-21T11:00:00.000Z",
    synthetic: true,
    transport: "mock",
    live_enabled: false,
    connected_by: "fx-editor",
    connected_at: T,
    last_refresh_at: null,
    last_health_code: "OK",
    revoked_by: null,
    revoked_at: null,
    version: 1,
    updated_at: T,
    token_stored: true,
    ...over,
  };
}

export const YT_CONNECTIONS = {
  items: [ytConn("fx-acc-yt"), ytConn("fx-acc-yt2", { connection_id: "fx-conn-2", youtube_channel_id: "UCfixture000000000000002", channel_title: null, status: "needs_reauth", granted_scopes: [`${U}youtube.readonly`], last_health_code: "INVALID_GRANT" })],
};

export const ACCOUNTS_M39 = {
  items: [
    account("fx-acc-yt", "youtube", "connected_synthetic", "ENABLED_PLANNING"),
    account("fx-acc-yt2", "youtube", "draft", "ENABLED_PLANNING"),
    account("fx-acc-yt3", "youtube", "draft", "ENABLED_PLANNING"),
    account("fx-acc-ig", "instagram", "disabled", "DISABLED_BY_SCOPE"),
    account("fx-acc-wa", "whatsapp", "connected_synthetic", "ENABLED_PLANNING"),
  ],
  total: 5,
  limit: 100,
  offset: 0,
};

export const CAPABILITIES = {
  items: [
    { platform: "youtube", adapter: "youtube", formats: ["youtube_short", "youtube_longform"], native_scheduling: true, receipt_lookup: true, reconcile_by_lookup: true, resumable_upload: true, thumbnails: true, analytics: true, oauth: true, delivery_queue: "media", max_attempts: 5, transport: "mock", synthetic: true, sources: ["https://developers.google.com/youtube/v3/docs/videos/insert"] },
  ],
  disabled_platforms: ["facebook", "instagram", "telegram", "website", "x"],
  live_publishing_enabled: false,
};

export function job(id: string, state: string, over: Record<string, unknown> = {}) {
  return {
    job_id: id,
    brand_id: "fx-brand-a",
    property_id: null,
    platform: "youtube",
    account_id: "fx-acc-yt",
    idempotency_key: `fx-idem-${id}`,
    billable_key: "e".repeat(64),
    request_sha256: "f".repeat(64),
    asset_sha256: SHA_A,
    content_version: 1,
    format: "youtube_short",
    content: { title: "Fixture short", privacy_status: "private" },
    approval_id: "fx-approval-0001",
    not_before: null,
    state,
    attempts: 1,
    max_attempts: 5,
    platform_ref: null,
    receipt: null,
    last_code: null,
    next_attempt_at: null,
    automated: false,
    takeover_fence: 0,
    synthetic: true,
    live_enabled: false,
    created_by: "fx-editor",
    version: 2,
    created_at: T,
    updated_at: T,
    ...over,
  };
}

export const JOBS = {
  items: [
    job("fx-job-pub", "PUBLISHED", { platform_ref: "fxvideo0001", receipt: { synthetic: true, delivery_ref: "fx-delivery-1", publish_at: "2026-12-22T10:00:00Z" } }),
    job("fx-job-amb", "RECONCILE_REQUIRED", { last_code: "SANDBOX_DELIVERY_AMBIGUOUS", attempts: 2 }),
    job("fx-job-held", "HELD", { last_code: "APPROVAL_REQUIRED", attempts: 0, automated: true }),
  ],
};

export const HISTORY = {
  items: [
    { seq: 1, event: "submitted", state: "PENDING", code: null, detail: {}, actor_id: "fx-editor", created_at: T },
    { seq: 2, event: "ambiguous", state: "RECONCILE_REQUIRED", code: "SANDBOX_DELIVERY_AMBIGUOUS", detail: { attempt: 2 }, actor_id: "fx-editor", created_at: T },
  ],
};

export const YT_READINESS = {
  status: "NOT_READY",
  project_id_configured: false,
  project_id: null,
  // Backend quirk reproduced: keys are environment-variable names (not snake_case).
  credentials: { GOOGLE_CLIENT_ID: "absent", GOOGLE_CLIENT_SECRET: "absent", YOUTUBE_API_KEY: "present", BN_YOUTUBE_TOKEN_KEY: "absent" },
  redirect_uris: [],
  real_transport_flag: false,
  real_transport_usable: false,
  quota: { daily_units: 10000, daily_uploads: 100, source: "DOCUMENTED_DEFAULT" },
  chunk_bytes: 8388608,
  reasons: [
    { code: "GOOGLE_CLIENT_ID_ABSENT", detail: "GOOGLE_CLIENT_ID is not configured" },
    { code: "GOOGLE_PROJECT_ID_ABSENT", detail: "Google Cloud project id not configured" },
  ],
  owner_actions_pending: ["OAuth consent screen + test users", "named human GO before any live upload (T47/T50/T51)"],
  transport: "mock",
  live_publishing_enabled: false,
};

export const YT_QUOTA = { day: "2026-12-21", project_usage: { units: 1700, uploads: 1, "videos.insert": 1600 }, daily_units: 10000, daily_uploads: 100, source: "DOCUMENTED_DEFAULT", source_url: "https://developers.google.com/youtube/v3/determine_quota_cost", accessed: "2026-12-22", scope: "PROJECT_WIDE" };

export const COMPARE = {
  account_id: "fx-acc-yt",
  current: true,
  previous: false,
  current_figures: { state: "current", fetched_at: "2026-12-22T08:00:00.000Z", revision: 1 },
  previous_figures: null,
  synthetic: true,
  metrics: [
    { metric: "views", current: 1200, previous: 1000, delta: 200, delta_pct: 20 },
    { metric: "average_view_duration_seconds", current: 41.5, previous: null, delta: null, delta_pct: null },
    { metric: "shares", current: null, previous: null, delta: null, delta_pct: null },
  ],
};

export const PROPOSALS = {
  account_id: "fx-acc-yt",
  status: "PROPOSED",
  applied: false,
  requires_human_approval: true,
  proposals: [{ kind: "content_review", metric: "views", evidence: { delta_pct: -25 }, proposal: "views fell by at least 20%: review topics", status: "PROPOSED", applied: false }],
  not_reported: ["shares"],
  synthetic: true,
  note: "synthetic snapshots; proposals only",
};

export const SNAPSHOTS = {
  items: [
    { snapshot_id: "fx-snap-1", account_id: "fx-acc-yt", level: "channel", video_id: null, source: "analytics_api", period_start: "2026-11-23", period_end: "2026-12-20", metrics: { views: 1200, shares: null }, availability: { views: "reported", shares: "not_reported" }, synthetic: true, content_sha256: SHA_B, revision: 1, superseded: false, fetched_at: "2026-12-22T08:00:00.000Z", state: "current" },
  ],
};

export function invitation(id: string, status: string, over: Record<string, unknown> = {}) {
  return {
    invitation_id: id,
    tenant_id: "fx-client-a",
    actor_id: `fx-invitee-${id}`,
    display_name: `Invitee ${id}`,
    roles: ["sandbox_approver"],
    kind: "client",
    brand_id: "fx-brand-a",
    account_ids: null,
    email_normalized: "invitee@example.test",
    subject_binding: null,
    status,
    expires_at: "2026-12-24T10:00:00.000Z",
    failed_attempts: 0,
    created_by: "fx-editor",
    created_at: T,
    version: 1,
    ...over,
  };
}

export const INVITATIONS = { items: [invitation("fx-inv-1", "pending", { version: 3 }), invitation("fx-inv-2", "accepted")], total: 2 };

export const EVENTS = { items: [{ event_id: "fx-ev-1", actor_id: "fx-writer", from_status: "invited", to_status: "active", member_version: 2, changed_by: "invitation:fx-inv-0", reason: "invitation accepted", detail: {}, created_at: T }], total: 1 };

/** Dual-independent approval with one valid sign-off, one invalidated by a content revision (microsecond timestamps). */
export const SIGNOFFS = {
  approval_id: "fx-approval-0001",
  decision: "PENDING",
  content_version: 2,
  asset_hash: "b".repeat(64),
  requirement: {
    policy: "dual_independent",
    policy_source: "brand",
    min_signers: 2,
    financial_review_required: true,
    human_required: true,
    regulated_content: true,
    client_regulated: true,
    run_min_approvers: null,
    collected: 1,
    financial_collected: false,
    signers: [{ approver_id: "fx-approver", capacity: "content", signed_at: "2026-12-21T10:01:02.123456Z" }],
    satisfied: false,
    missing: ["1 more independent approver", "a financial_reviewer sign-off"],
    legacy_single_record: false,
  },
  history: [
    { signoff_id: "fx-so-1", approver_id: "fx-other-approver", capacity: "content", decision: "approve", content_version: 1, asset_hash: "9".repeat(64), human: true, signed_at: "2026-12-20T09:00:00.654321Z", expires_at: "2026-12-23T09:00:00.654321Z" },
    { signoff_id: "fx-so-2", approver_id: "fx-approver", capacity: "content", decision: "approve", content_version: 2, asset_hash: "b".repeat(64), human: true, signed_at: "2026-12-21T10:01:02.123456Z", expires_at: "2099-12-24T10:01:02.123456Z" },
  ],
  publish_authorization: { authorized: false, reason: "APPROVAL_NOT_GO" },
  synthetic: true,
};

export const PROVIDERS = {
  items: [
    { provider_id: "mock", kind: "mock", enabled: true, configured: true, decision: "MOCK", circuit_state: "CLOSED", approved_cap_microcredits: 0, real_calls_total: 0, last_error_kind: null, supported_operations: ["text"], synthetic: true },
    { provider_id: "openai", kind: "real", enabled: false, configured: false, decision: "SCOPE_AFTER_APPROVAL", circuit_state: "CLOSED", approved_cap_microcredits: 0, real_calls_total: 0, last_error_kind: null, supported_operations: ["text", "image"], synthetic: false },
    { provider_id: "heygen", kind: "real", enabled: false, configured: true, decision: "SCOPE_AFTER_APPROVAL", circuit_state: "CLOSED", approved_cap_microcredits: 0, real_calls_total: 0, last_error_kind: null, supported_operations: ["presenter_video"], synthetic: false },
  ],
  real_execution: "DISABLED",
  checked_at: T,
  synthetic: true,
};

export const PRESENTER = { blockers: ["REAL_EXECUTION_DISABLED", "CONSENT_REGISTRY_ABSENT"], consent_registry: "ABSENT", consents: [], rate_configured: false, service_decision: "SCOPE_AFTER_APPROVAL", providers: ["mock", "heygen"], publish: "BLOCKED", real_execution_enabled: false, renderer_available: true, synthetic: true };

export const EL_READINESS = {
  provider: "elevenlabs",
  ready: false,
  checks: [
    { check: "api_key", status: "FAIL", code: "ELEVENLABS_API_KEY_ABSENT", detail: "ELEVENLABS_API_KEY: absent" },
    { check: "voice_consent", status: "FAIL", code: "VOICE_CONSENT_MISSING", detail: "consent on record for no language voice(s) of ['en', 'hi']" },
    { check: "activation", status: "NOT_CHECKED", code: null, detail: "database records are checked by the CLI" },
  ],
  missing: ["ELEVENLABS_API_KEY_ABSENT", "VOICE_CONSENT_MISSING"],
  voices: { en: "fx-voice-en", hi: "fx-voice-hi" },
  model_id: "eleven_multilingual_v2",
  next_actions: [
    { order: 4, who: "owner", action: "record voice consent" },
    { order: 1, who: "owner", action: "put the key in .env" },
  ],
  network_calls: 0,
  real_execution: "DISABLED",
  checked_at: T,
  synthetic: true,
};

export const WORKERS = { core_pollers: null, core_queue: "proto-core", dispatch: "inline", limits: {}, media_pollers: 1, media_queue: "proto-media", note: "fixture", synthetic: true };

export const WA_READINESS = {
  status: "EXPERIMENTAL_DISABLED_BY_DEFAULT",
  env: "dev",
  experimental_allowed: true,
  experimental_reason: "SANDBOX_EXPERIMENTAL",
  gateway_flag: false,
  gateway_url: "http://127.0.0.1:47811",
  transport: "mock",
  // Backend quirk reproduced: keyed by the secret NAME.
  credentials: { BN_WA_GATEWAY_SECRET: "absent" },
  default_path: "MANUAL_ADMIN_WORK_ORDER",
  live_publishing_enabled: false,
  engine_real_sends: "REFUSED_UNTIL_LIVE_GATE (T47/T50/T51)",
  platform_terms: "unofficial clients violate WhatsApp's Terms; see docs/sandbox/WHATSAPP_GATEWAY.md",
};

export function waAccount(id: string, over: Record<string, unknown> = {}) {
  return {
    account_id: id,
    brand_id: "fx-brand-a",
    mode: "manual",
    engine: null,
    connection_state: "none",
    test_account: false,
    destination_id: null,
    destination_type: null,
    enforcement_code: null,
    enforcement_at: null,
    enforcement_until: null,
    transport: "mock",
    synthetic: true,
    live_enabled: false,
    created_by: "fx-editor",
    version: 1,
    created_at: T,
    updated_at: T,
    lease: null,
    kill_switch: null,
    blocked: null,
    unresolved_ambiguous: [],
    ...over,
  };
}

export const WA_LEASE = { lease_id: "fx-lease-1", engine: "baileys", fence: 3, holder: "operator:fx-editor", acquired_at: T, heartbeat_at: T, expires_at: "2099-12-21T10:02:00.000Z", released_at: null, version: 4, active: true };

export const WA_ACCOUNTS = {
  items: [
    waAccount("fx-acc-wa"),
    waAccount("fx-acc-wa2", { mode: "experimental", engine: "baileys", connection_state: "qr_pending", test_account: true, destination_id: "120363000000000001@newsletter", destination_type: "channel", lease: WA_LEASE, unresolved_ambiguous: ["fx-gw-key-1"] }),
    waAccount("fx-acc-wa3", { mode: "experimental", engine: "wwebjs", connection_state: "connected", test_account: true, lease: { ...WA_LEASE, engine: "wwebjs" } }),
    waAccount("fx-acc-wa4", { mode: "experimental", engine: "baileys", connection_state: "disconnected", enforcement_code: "ENFORCEMENT_RESTRICTED", enforcement_at: T, blocked: "ENFORCEMENT_RESTRICTED" }),
  ],
};

export const WA_CAPS = {
  account_id: "fx-acc-wa3",
  engine: "wwebjs",
  mode: "experimental",
  items: [
    { engine: "wwebjs", destination_type: "channel", operation: "send_text", status: "UNVERIFIED", policy: "EXPERIMENTAL_TEST_ACCOUNT_ONLY", evidence: [{ url: "https://docs.wwebjs.dev/", accessed: "2026-12-22", note: "fixture" }] },
    { engine: "wwebjs", destination_type: "community", operation: "send_text", status: "UNSUPPORTED", policy: "EXPERIMENTAL_TEST_ACCOUNT_ONLY", evidence: [] },
    { engine: "wwebjs", destination_type: "direct", operation: "send_text", status: "UNSUPPORTED", policy: "REFUSED_BY_POLICY", evidence: [] },
  ],
};

export const WA_LEDGER = {
  items: [
    { seq: 2, job_id: "fx-job-wa", attempt: 2, path: "experimental", engine: "baileys", fence: 2, gateway_key: "fx-gw-key-2", content_sha256: SHA_A, state: "REFUSED", code: "FENCE_STALE", message_id: null, detail: { observed_at: "2026-12-21T10:00:00.123456+00:00" }, synthetic: true, actor_id: "fx-editor", created_at: T },
    { seq: 1, job_id: "fx-job-wa", attempt: 1, path: "experimental", engine: "baileys", fence: 2, gateway_key: "fx-gw-key-1", content_sha256: SHA_A, state: "AMBIGUOUS", code: "GATEWAY_UNREACHABLE", message_id: null, detail: {}, synthetic: true, actor_id: "fx-editor", created_at: T },
  ],
};

export const WA_EVENTS = { items: [{ seq: 1, event: "engine.switched", engine: "wwebjs", code: "ENGINE_SWITCHED", detail: { from: "baileys" }, source: "backend", actor_id: "fx-editor", created_at: T }] };

export const WA_JOB = job("fx-job-wa", "RECONCILE_REQUIRED", { platform: "whatsapp", account_id: "fx-acc-wa", format: "whatsapp_channel_update", last_code: "MANUAL_WORK_ORDER_ISSUED" });

export function m39Gets(ctx: unknown): Record<string, unknown> {
  return {
    ...m38Gets(ctx),
    accounts: ACCOUNTS_M39,
    "publishing/policies": { items: [] },
    "publishing/hand-overs": { items: [] },
    "youtube/connections": YT_CONNECTIONS,
    "youtube/readiness": YT_READINESS,
    "youtube/quota": YT_QUOTA,
    "publishing/capabilities": CAPABILITIES,
    "publishing/jobs": JOBS,
    "publishing/jobs/fx-job-amb": JOBS.items[1],
    "publishing/jobs/fx-job-pub": JOBS.items[0],
    "publishing/jobs/fx-job-amb/history": HISTORY,
    "publishing/jobs/fx-job-pub/history": { items: [] },
    "youtube/accounts/fx-acc-yt/analytics/pieces": { account_id: "fx-acc-yt", days: 7, enough: 5, timezone: "UTC", timezone_set: false, synthetic: true, waiting: 0, pieces: [], differences: [], fetched: null },
    "youtube/accounts/fx-acc-yt/analytics/compare": COMPARE,
    "youtube/accounts/fx-acc-yt/analytics/proposals": PROPOSALS,
    "youtube/accounts/fx-acc-yt/analytics/snapshots": SNAPSHOTS,
    "clients/fx-client-a/invitations": INVITATIONS,
    "clients/fx-client-a/team/fx-writer/events": EVENTS,
    "approvals/fx-approval-0001/signoffs": SIGNOFFS,
    providers: PROVIDERS,
    "creative/video/presenter/readiness": PRESENTER,
    "media/workers": WORKERS,
    "whatsapp/readiness": WA_READINESS,
    "whatsapp/accounts": WA_ACCOUNTS,
    "whatsapp/accounts/fx-acc-wa3/capabilities": WA_CAPS,
    "whatsapp/accounts/fx-acc-wa3/ledger": WA_LEDGER,
    "whatsapp/accounts/fx-acc-wa3/events": WA_EVENTS,
    "providers/elevenlabs/readiness": EL_READINESS,
  };
}

export { T };
