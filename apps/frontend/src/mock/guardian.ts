/**
 * SYNTHETIC Guardian run samples for Offline Demo Mode (shape: generated GuardianRunList, as built by the backend's
 * sandbox/guardian_router.guardian_summary). The texts mirror the backend's own W27/W28 summary wording; every id is
 * a neutral placeholder. Nothing here is evidence, a real incident, a real backup or a real approval.
 */
import type { GuardianRunList } from "../contracts/generated";

const BRAND = "brand-synthetic-a";

export const MOCK_GUARDIAN_BRAND = BRAND;

const W27_P0 = [
  "independent watchdog state MISSING: a total outage could go undetected; UNKNOWN, never green (sample)",
  "backup MISSING: no LATEST pointer to a verified backup (P0)",
  "restore not verified by a receipt for the latest verified backup (P0 until a human drill proves it)",
];

export const MOCK_CONTINUITY_RUNS: GuardianRunList = {
  items: [
    {
      execution_id: "00000000-0000-4000-8000-0000000c0027",
      status: "HELD",
      spec_workflow_id: "W27",
      workflow: "W27",
      approval_id: null,
      approval_decision: null,
      failure_code: "P0_UNVERIFIED",
      failure_message: `P0 open: ${W27_P0.join("; ")}`,
      guardian_status: "P0_OPEN",
      p0: W27_P0,
      approval_level: null,
      payload: [
        "Provider errors: {} (nothing retried here; uncertain charges reconciled, never duplicated).",
        "Billing: 0/0 green, 0 alert(s), isolated []; no recharge.",
        "Watchdog MISSING: WATCHDOG_UNOBSERVABLE; 0 open incident(s), 0 escalated, 0 duplicate(s) suppressed; never acked/reset.",
        "Failover: 0 lane(s) degraded and held; nothing switched.",
        "Backup MISSING (none); restore UNVERIFIED; no restore executed.",
        ...W27_P0.map((x) => `P0: ${x}`),
        "Approve to accept this continuity evidence; nothing is retried, restored, recharged or published.",
      ].join("\n"),
      report: {
        provider_errors: { rows: [], synthetic: true },
        billing: { rows: [], alerts: 0, isolated_providers: [], all_green: false, synthetic: true },
        watchdog: { watchdog_status: "MISSING", detection: "WATCHDOG_UNOBSERVABLE", incidents: [], escalated: 0, duplicates_suppressed: 0, synthetic: true },
        failover: { degraded: 0, synthetic: true },
        backup: { backup_status: "MISSING", latest_backup_id: null, restore: "UNVERIFIED", p0: W27_P0.slice(1), synthetic: true },
      },
      created_at: "2026-12-18T09:10:00.000Z",
      probed: false,
      restored: false,
      recharged: false,
      applied: false,
      published: false,
      synthetic: true,
    },
  ],
  next_cursor: null,
  synthetic: true,
};

export const MOCK_LIFECYCLE_RUNS: GuardianRunList = {
  items: [
    {
      execution_id: "00000000-0000-4000-8000-0000000c0028",
      status: "AWAITING_APPROVAL",
      spec_workflow_id: "W28",
      workflow: "W28",
      approval_id: "00000000-0000-4000-8000-0000000a0028",
      approval_decision: "PENDING",
      failure_code: null,
      failure_message: null,
      guardian_status: "UNKNOWN",
      p0: [],
      approval_level: "sandbox_review",
      payload: [
        "Assets: 1 (0 expired and blocked, 1 unknown flagged, 0 renewal notice(s)).",
        "Endpoints: 0 alert/unknown; new publishing blocked for []; nothing probed.",
        "Credentials: halted [], held []; 0 privilege expansion(s) refused, 0 silent model downgrade(s) refused.",
        "Capacity: UNKNOWN (0 overloaded lane(s) isolated).",
        "Approve to accept this lifecycle evidence; nothing is renewed, probed, granted or published.",
      ].join("\n"),
      report: {
        assets: { rows: [{ asset_id: "asset-sample-1", kind: "domain", state: "UNKNOWN" }], blocked: [], flagged: ["asset-sample-1"], notices: [], synthetic: true },
        endpoints: { rows: [], alerts: 0, publishing_blocked_destinations: [], synthetic: true },
        credentials: { rows: [], halted_lanes: [], held_lanes: [], privilege_expansions_refused: 0, model_downgrades: 0, synthetic: true },
        capacity: { rows: [], overall: "UNKNOWN", isolated_lanes: [], synthetic: true },
      },
      created_at: "2026-12-18T09:20:00.000Z",
      probed: false,
      restored: false,
      recharged: false,
      applied: false,
      published: false,
      synthetic: true,
    },
    {
      execution_id: "00000000-0000-4000-8000-0000000c0128",
      status: "HELD",
      spec_workflow_id: "W28",
      workflow: "W28",
      approval_id: null,
      approval_decision: null,
      failure_code: "NO_OBSERVATIONS",
      failure_message: "no asset, endpoint, credential or capacity observation: nothing to evidence",
      guardian_status: "UNKNOWN",
      p0: [],
      approval_level: "sandbox_review",
      payload: null,
      report: null,
      created_at: "2026-12-18T09:05:00.000Z",
      probed: false,
      restored: false,
      recharged: false,
      applied: false,
      published: false,
      synthetic: true,
    },
  ],
  next_cursor: null,
  synthetic: true,
};
