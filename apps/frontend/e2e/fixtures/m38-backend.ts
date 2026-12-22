/**
 * Hermetic fixtures for the Mission 38 lane D specs (connected-fixtures project), on top of the Mission 37 ones.
 * The lane A and lane E routes are being built in parallel: these shapes follow the lane D brief (team,
 * notifications, audit, media, analytics, schedule detail with `temporal`, run detail with `stages`) plus one ASSUMED
 * route (GET /automations/{id}/versions/{v}). Central reconciles at merge. Synthetic test data, never evidence.
 */
import { CATALOG, DEFINITION, T, account, automation, m37Gets, run } from "./m37-backend";

export const T2 = "2026-12-21T10:05:00.000Z";
export const T3 = "2026-12-21T10:07:30.000Z";

export function member(id: string, roles: string[], over: Record<string, unknown> = {}) {
  return { actor_id: id, display_name: `Fixture ${id}`, roles, brand_id: null, status: "active", version: 1, created_at: T, updated_at: T, ...over };
}

export const TEAM = {
  items: [member("fx-editor", ["tenant_admin", "brand_editor", "publisher"]), member("fx-writer", ["brand_editor"], { brand_id: "fx-brand-a", version: 4 }), member("fx-old", ["client_viewer"], { status: "disabled", version: 2 })],
  total: 3,
};

export function notification(id: string, read: boolean, severity = "warning") {
  return { notification_id: id, kind: "run_failed", severity, title: `Fixture notice ${id}`, detail: "a synthetic run needs attention", subject_type: "automation_run", subject_id: "fx-run-failed", brand_id: "fx-brand-a", created_at: T, read_at: read ? T2 : null };
}

export const NOTIFICATIONS = { items: [notification("fx-ntf-1", false, "critical"), notification("fx-ntf-2", true, "info")], total: 2 };
export const UNREAD = { items: [notification("fx-ntf-1", false, "critical")], total: 3 };

export const AUDIT = {
  items: [
    { seq: 41, action: "account.created", actor_id: "fx-editor", subject_type: "social_account", subject_id: "fx-acc-yt", brand_id: "fx-brand-a", created_at: T },
    { seq: 42, action: "automation.version.approved", actor_id: "fx-approver", subject_type: "automation", subject_id: "fx-auto-1", brand_id: "fx-brand-a", created_at: T2 },
  ],
  total: 2,
};

const SHA_IMG = "1".repeat(64);
const SHA_VID = "2".repeat(64);
export const MEDIA = {
  items: [
    { sha256: SHA_IMG, kind: "image", mime: "image/png", bytes: 20480, brand_id: "fx-brand-a", created_at: T, source: "render", synthetic: true, run_id: "fx-run-failed" },
    { sha256: SHA_VID, kind: "video", mime: "video/mp4", bytes: 3145728, brand_id: "fx-brand-a", created_at: T2, source: "provider", synthetic: true, run_id: null },
  ],
  total: 2,
};

/** Analytics with deliberate nulls: every null must render as "not reported", never 0. */
export const ANALYTICS = {
  month: "2026-12",
  brands: [
    { brand_id: "fx-brand-a", runs: { total: 5, succeeded: 3, failed: 1, held: 0 }, content_packages: 4, approvals_pending: 2, provider_requests: { mock: 12, real: 0 } },
    { brand_id: "fx-brand-b", runs: { total: null, succeeded: null, failed: null, held: null }, content_packages: null, approvals_pending: null, provider_requests: null },
  ],
  totals: { runs: { total: 5, succeeded: 3, failed: 1, held: 0 }, content_packages: null, approvals_pending: 2, provider_requests: { mock: 12, real: 0 } },
};

export function scheduleDetail(over: Record<string, unknown> = {}, temporal: Record<string, unknown> | null = {}) {
  return {
    schedule_id: "fx-sched-1",
    automation_id: "fx-auto-1",
    kind: "daily",
    spec: { times: ["09:00"] },
    timezone: "Asia/Kolkata",
    status: "active",
    next_run_at: "2026-12-22T03:30:00.000Z",
    production_enabled: false,
    version: 0,
    missed_policy: "skip",
    account_id: null,
    temporal:
      temporal === null
        ? null
        : {
            schedule_id: "bn-sched-fx-sched-1",
            state: "active",
            next_action_times: ["2026-12-22T03:30:00.000Z", "2026-12-23T03:30:00.000Z", "2026-12-24T03:30:00.000Z"],
            recent_actions: [{ scheduled_at: "2026-12-21T03:30:00.000Z", started_at: "2026-12-21T03:30:01.000Z", run_id: "fx-run-sched" }],
            overlap_policy: "skip",
            catchup_window_s: 900,
            ...temporal,
          },
    ...over,
  };
}

export function stage(name: string, status: string, over: Record<string, unknown> = {}) {
  return { stage: name, status, started_at: status === "pending" ? null : T, finished_at: ["succeeded", "failed", "skipped"].includes(status) ? T2 : null, error_code: null, explanation: null, ...over };
}

export function runDetail(id: string, status: string, stages: unknown[] | null, over: Record<string, unknown> = {}) {
  return { ...run(id, status), production_run_id: "fx-prod-run-1", stages, created_at: T, started_at: T, finished_at: null, ...over };
}

/** v1 of the fixture automation: no research node, a different budget (for the version diff). */
export const V1_DEFINITION = {
  ...DEFINITION,
  nodes: DEFINITION.nodes.filter((n) => n.type !== "research").map((n) => (n.type === "script_generation" ? { ...n, config: { tone: "friendly" } } : n)),
  edges: [{ from: "manual_trigger_0", to: "script_generation_2" }, ...DEFINITION.edges.filter((e) => !e.from.startsWith("research") && !e.to.startsWith("research") && e.from !== "manual_trigger_0")],
  settings: { content_format: "whatsapp_text", budget_microcredits: 10000 },
};

export function m38Gets(ctx: unknown): Record<string, unknown> {
  return {
    ...m37Gets(ctx),
    "clients/fx-client-a/team": TEAM,
    "clients/fx-client-a/notifications": NOTIFICATIONS,
    "clients/fx-client-a/audit": AUDIT,
    "clients/fx-client-a/media": MEDIA,
    "clients/fx-client-a/analytics": ANALYTICS,
    "automations/schedules/fx-sched-1": scheduleDetail(),
    "automations/runs/fx-run-failed": runDetail("fx-run-failed", "failed", [stage("research", "succeeded"), stage("script", "failed", { error_code: "CLIENT_SPEND_LIMIT_EXCEEDED", explanation: "the reserved ceiling would pass the client's monthly limit" }), stage("qa", "pending")], { error_code: "CLIENT_SPEND_LIMIT_EXCEEDED", finished_at: T3 }),
    "automations/fx-auto-1/versions/1": { version: 1, state: "SUPERSEDED", definition_sha256: "b".repeat(64), created_by: "fx-other", created_at: T, approved_by: null, approved_at: null, definition: V1_DEFINITION },
    accounts: {
      items: [account("fx-acc-yt", "youtube", "draft", "ENABLED_PLANNING"), account("fx-acc-ig", "instagram", "disabled", "DISABLED_BY_SCOPE"), account("fx-acc-wa", "whatsapp", "connected_synthetic", "ENABLED_PLANNING")],
      total: 3,
      limit: 100,
      offset: 0,
    },
  };
}

export { CATALOG, DEFINITION, T, automation };
