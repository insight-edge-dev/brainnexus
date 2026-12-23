/**
 * Hermetic fixtures for the Mission 38 lane D specs (connected-fixtures project), on top of the Mission 37 ones.
 * The lane A and lane E routes are being built in parallel: these shapes follow the lane D brief (team,
 * notifications, audit, media, analytics, schedule detail with `temporal`, run detail with `stages`) plus one ASSUMED
 * route (GET /automations/{id}/versions/{v}). Central reconciles at merge. Synthetic test data, never evidence.
 * Mission 40 PB: the schedule detail and run detail fixtures follow the backend wire models (ScheduleStateOut,
 * RunDetailOut); PATCH / cancel / retry answers are flat rows, as the backend returns them.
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

/** A flat schedule row (automation detail ``schedules[]``; the PATCH /automations/schedules/{id} response). */
export function scheduleRow(over: Record<string, unknown> = {}) {
  return {
    schedule_id: "fx-sched-1",
    automation_id: "fx-auto-1",
    kind: "daily",
    spec: { times: ["09:00"] },
    timezone: "Asia/Kolkata",
    status: "active",
    status_reason: null,
    next_run_at: "2026-12-22T03:30:00.000Z",
    production_enabled: false,
    version: 0,
    missed_policy: "skip",
    account_id: null,
    ...over,
  };
}

export const FIRE_WF = "bn-fire-fx-sched-1-20261221T0330";

/** One scheduler fire row as GET /automations/schedules/{id} returns it in ``fires[]`` (detail jsonb included). */
export function fireRow(over: Record<string, unknown> = {}) {
  return {
    fire_id: "fx-fire-1",
    schedule_id: "fx-sched-1",
    slot: "2026-12-21T03:30:00.000Z",
    source: "temporal",
    outcome: "executed",
    reason: null,
    explanation: null,
    run_id: "fx-run-sched",
    run_status: "awaiting_approval",
    workflow_id: FIRE_WF,
    attempts: 1,
    escalated: false,
    detail: { timing: { nominal_slot: "2026-12-21T03:30:00.000Z", activity_scheduled_at: "2026-12-21T03:30:01.000Z", activity_started_at: "2026-12-21T03:30:02.000Z", queue_delay_s: 2, attempt: 1 } },
    created_at: "2026-12-21T03:30:02.000Z",
    updated_at: "2026-12-21T03:30:05.000Z",
    ...over,
  };
}

/**
 * Wire shape of GET /automations/schedules/{id} (automation_router.ScheduleStateOut: schedule, temporal, fires,
 * in_sync). Temporal says ``present`` for a live Schedule and lists recent actions by workflow id; the Studio maps
 * them to runs through the fire history. ``temporal === null`` models a backend that reports no Temporal block.
 */
export function scheduleDetail(over: Record<string, unknown> = {}, temporal: Record<string, unknown> | null = {}, fires: unknown[] | null = [fireRow()], inSync: boolean | null = true) {
  return {
    schedule: scheduleRow(over),
    temporal:
      temporal === null
        ? null
        : {
            temporal_schedule_id: "bn-sched-fx-sched-1",
            state: "present",
            next_action_times: ["2026-12-22T03:30:00.000Z", "2026-12-23T03:30:00.000Z", "2026-12-24T03:30:00.000Z"],
            recent_actions: [{ scheduled_at: "2026-12-21T03:30:00.000Z", started_at: "2026-12-21T03:30:01.000Z", workflow_id: FIRE_WF }],
            overlap_policy: "skip",
            catchup_window_s: 900,
            task_queue: "proto-core-scheduler",
            ...temporal,
          },
    fires,
    in_sync: inSync,
    synthetic: true,
  };
}

export function stage(name: string, status: string, over: Record<string, unknown> = {}) {
  return { stage: name, status, started_at: status === "pending" ? null : T, finished_at: ["succeeded", "failed", "skipped"].includes(status) ? T2 : null, error_code: null, explanation: null, ...over };
}

/** A flat run row (POST /automations/runs/{id}/cancel and /retry return RunOut). */
export function runRow(id: string, status: string, over: Record<string, unknown> = {}) {
  return { ...run(id, status), created_at: T, started_at: T, finished_at: null, ...over };
}

const DETAIL_KEYS = new Set(["production_run_id", "failure", "fire", "timing", "waiting_for", "progress_error", "controls"]);

/**
 * Wire shape of GET /automations/runs/{id} (automation_router.RunDetailOut): the run row nested under ``run`` plus
 * stage progress, failure, controls, fire and timing. ``stages === null`` models progress the backend could not read
 * (``progress.error``). ``over`` keys for the detail itself (production_run_id, failure, fire, timing, waiting_for,
 * progress_error, controls) go to the top level; everything else is a run-row field.
 */
export function runDetail(id: string, status: string, stages: unknown[] | null, over: Record<string, unknown> = {}) {
  const runOver = Object.fromEntries(Object.entries(over).filter(([k]) => !DETAIL_KEYS.has(k)));
  const r = runRow(id, status, runOver) as Record<string, unknown>;
  const prod = "production_run_id" in over ? (over.production_run_id as string | null) : "fx-prod-run-1";
  const code = (r.error_code as string | null | undefined) ?? null;
  return {
    run: r,
    status,
    production_run_id: prod,
    stages: stages ?? [],
    progress: {
      production_run_id: prod,
      stages: stages ?? [],
      counts: {},
      run_status: null,
      waiting_for: over.waiting_for ?? null,
      ...(stages === null ? { error: (over.progress_error as string | undefined) ?? "KeyError" } : {}),
    },
    failure: "failure" in over ? over.failure : code ? { error_code: code, explanation: "see the stage detail of the production run", message: null } : null,
    controls: over.controls ?? { retry: { allowed: true, attempt: 1, max_attempts: 3, attempts_left: 2, reason: null }, cancel: { allowed: true } },
    fire: over.fire ?? null,
    timing: "timing" in over ? over.timing : { scheduled_for: r.scheduled_for ?? null, started_at: T, finished_at: r.finished_at ?? null, start_delay_s: null, duration_s: null },
    synthetic: true,
    published: false,
  };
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
