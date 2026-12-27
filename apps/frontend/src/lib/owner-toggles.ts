/**
 * Mission 41 lane H (RC4 QA501-Q03-03 owner toggles, T15; QA501-Q07-05 / QA501-Q09-02 change control, T18; sandbox,
 * pre-T00): typed clients and pure display helpers for the owner-toggle panel (cockpit) and the change-control
 * columns of the Learning Center. The backend decides everything (scope, authority, the four states, holds); these
 * helpers only format what it returned. A missing value reads "not reported", never a default.
 *
 * GET/POST /sandbox/v1/owner-toggles · POST /sandbox/v1/learning/health-check.
 */
import type {
  LearningChangeControl,
  LearningHealthIn,
  LearningHealthIsolation,
  LearningHealthOut,
  LearningProposalOut,
  OwnerToggleEvent,
  OwnerToggleIn,
  OwnerToggleStatus,
  ToggleLive,
  ToggleRequested,
  ToggleScope,
} from "../contracts/generated";
import { formatUtc, humanize } from "./format";
import { NOT_REPORTED } from "./reported";
import { sandboxGet, sandboxPost } from "./sandbox-client";

function qs(params: Record<string, string | null | undefined>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) u.set(k, v);
  const s = u.toString();
  return s ? `?${s}` : "";
}

export function lhKey(prefix: string): string {
  const r = typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return `lh-${prefix}-${r}`;
}

export const ownerTogglesApi = {
  status: (q: { tenant_id?: string | null; brand_id?: string | null }) => sandboxGet<OwnerToggleStatus>(`owner-toggles${qs(q)}`),
  set: (body: OwnerToggleIn, key: string) => sandboxPost<OwnerToggleEvent>("owner-toggles", body, key),
};

export const changeControlApi = {
  healthCheck: (body: LearningHealthIn, key: string) => sandboxPost<LearningHealthOut>("learning/health-check", body, key),
};

export type Tone = "ok" | "warn" | "bad" | "idle";

// ---- owner toggles: the four states, kept apart --------------------------------------------------------------------
export function requestedText(r: ToggleRequested | null | undefined): string {
  if (!r) return NOT_REPORTED;
  const own = r.state === "NOT_RECORDED" ? "no owner request recorded" : `${r.state} requested`;
  const by = r.actor_id ? ` by ${r.actor_id}` : "";
  const inherited = r.inherited_off && typeof r.inherited_off.scope === "string" ? ` · OFF inherited from ${r.inherited_off.scope}` : "";
  return `${own}${by}${inherited}`;
}

function stateOf(o: Record<string, unknown> | null | undefined): string | null {
  return o && typeof o.state === "string" ? o.state : null;
}

export function approvedText(a: Record<string, unknown> | null | undefined): string {
  const s = stateOf(a);
  if (!s) return NOT_REPORTED;
  const src = typeof a?.source === "string" ? ` (${a.source})` : "";
  return `${s.replace(/_/g, " ")}${src}`;
}

export function stagedText(s: Record<string, unknown> | null | undefined): string {
  const st = stateOf(s);
  if (!st) return NOT_REPORTED;
  if (st === "NOT_APPLICABLE") return "not applicable";
  return st.replace(/_/g, " ");
}

export function liveText(l: ToggleLive | null | undefined): string {
  if (!l) return NOT_REPORTED;
  const why = l.real_blocked_by.length ? ` · real work blocked by ${l.real_blocked_by.join(", ")}` : "";
  const sandbox = l.sandbox_work === "NOT_APPLICABLE" ? "" : ` · test work ${l.sandbox_work.toLowerCase()}`;
  return `${l.state.replace(/_/g, " ")}${sandbox}${why}`;
}

export function liveTone(l: ToggleLive | null | undefined): Tone {
  if (!l) return "idle";
  return l.state === "LIVE" ? "ok" : l.state === "SANDBOX_ONLY" ? "warn" : "bad";
}

export function requestedTone(r: ToggleRequested | null | undefined): Tone {
  if (!r) return "idle";
  return r.effective === "OFF" ? "bad" : r.effective === "ON" ? "ok" : "idle";
}

/** A stable select value for a governed scope. */
export function scopeValue(s: Pick<ToggleScope, "brand_id" | "scope_kind" | "scope_key">): string {
  return `${s.brand_id ?? ""}|${s.scope_kind}|${s.scope_key}`;
}

/** The POST body for a scope row; the client/brand rows are the ``all`` scope. Never carries a cap. */
export function toggleBody(s: ToggleScope, requested: "ON" | "OFF", reason: string, tenantId?: string | null): OwnerToggleIn {
  return {
    tenant_id: tenantId ?? null,
    brand_id: s.brand_id ?? null,
    scope_kind: s.scope_kind as OwnerToggleIn["scope_kind"],
    scope_key: s.scope_key,
    requested,
    reason: reason.trim(),
  };
}

export function toggleFormErrors(reason: string, scope: string | null): string[] {
  const out: string[] = [];
  if (!scope) out.push("Choose the scope to turn OFF or ON.");
  const r = reason.trim();
  if (r.length < 3 || r.length > 500) out.push("Reason: 3–500 characters (recorded with your name in the audit chain).");
  return out;
}

/** The cancellation evidence an OFF recorded, as one line (counts as returned; missing → not reported). */
export function effectsText(fx: Record<string, unknown> | null | undefined, requested?: string): string {
  if (!fx || Object.keys(fx).length === 0) return "no effects recorded";
  const n = (k: string) => (typeof fx[k] === "number" ? String(fx[k]) : NOT_REPORTED);
  if (requested === "ON" || !("cancelled_runs_count" in fx)) {
    return typeof fx.note === "string" ? fx.note : "ON recorded: nothing resumed, nothing made live";
  }
  return [
    `${n("cancelled_runs_count")} queued runs cancelled`,
    `${n("paused_schedules_count")} schedules paused`,
    `${n("cancelled_jobs_count")} publication jobs cancelled`,
    `${n("released_reservations_count")} spend reservations released`,
  ].join(" · ");
}

// ---- change control (Learning Center) --------------------------------------------------------------------------
export const CC_TEXT: Record<string, string> = {
  STALE_BASE: "made against a version that is no longer active",
  POISONED_LINEAGE: "an input is quarantined, revoked, rejected, unreviewed collected data or itself held",
  LINEAGE_UNRESOLVED: "an input cannot be found in this client and brand",
  INTEGRITY_MISMATCH: "the stored version no longer matches its checksum",
  PAYLOAD_INVALID: "the stored version fails its schema",
  BENCHMARK_REGRESSION: "the stored version no longer passes the test benchmark",
};

export function ccText(code: string | null | undefined): string {
  if (!code) return NOT_REPORTED;
  return CC_TEXT[code] ?? code.replace(/_/g, " ").toLowerCase();
}

export interface LineageRow {
  kind: string;
  id: string | null;
  verdict: string | null;
  reason: string | null;
}

function rowsOf(v: unknown): LineageRow[] {
  if (!Array.isArray(v)) return [];
  return v
    .filter((x): x is Record<string, unknown> => !!x && typeof x === "object")
    .map((x) => ({
      kind: typeof x.kind === "string" ? x.kind : NOT_REPORTED,
      id: typeof x.id === "string" ? x.id : null,
      verdict: typeof x.verdict === "string" ? x.verdict : null,
      reason: typeof x.reason === "string" ? x.reason : typeof x.detail === "string" ? x.detail : null,
    }));
}

/** The lineage with the newest verdicts: the hold's (if held), else the recheck's, else the declared references. */
export function lineageRows(p: Pick<LearningProposalOut, "lineage" | "hold" | "recheck">): LineageRow[] {
  const held = rowsOf(p.hold?.lineage);
  if (held.length) return held;
  const rc = rowsOf(p.recheck?.lineage);
  if (rc.length) return rc;
  return rowsOf(p.lineage);
}

export function holdReasons(p: Pick<LearningProposalOut, "hold">): { code: string; detail: string }[] {
  const r = p.hold?.reasons;
  if (!Array.isArray(r)) return [];
  return r
    .filter((x): x is Record<string, unknown> => !!x && typeof x === "object")
    .map((x) => ({ code: typeof x.code === "string" ? x.code : NOT_REPORTED, detail: typeof x.detail === "string" ? x.detail : ccText(typeof x.code === "string" ? x.code : null) }));
}

export function recheckText(p: Pick<LearningProposalOut, "recheck" | "status">): string {
  const rc = p.recheck;
  if (rc && typeof rc.verifier === "string") {
    const at = typeof rc.rechecked_at === "string" ? `, ${formatUtc(rc.rechecked_at)}` : "";
    return `checked again by ${rc.verifier}${at}`;
  }
  return p.status === "HELD" ? "held: not checked again" : "not checked again by another person yet";
}

/**
 * The sandbox replay line. The enforced property is the replay's own writes on the live state (the backend refuses a
 * replay that wrote any); a digest that moved while the replay wrote nothing was another session's change.
 */
export function replayText(cc: Pick<LearningChangeControl, "replayed" | "replay_wrote_live_state" | "live_state_unchanged" | "concurrent_change"> | null | undefined): string {
  if (!cc?.replayed) return "not tried yet";
  const wrote = cc.replay_wrote_live_state;
  const own = wrote === false ? "changed nothing in use" : wrote === true ? "CHANGED THE SETTINGS IN USE" : cc.live_state_unchanged === true ? "settings in use as before" : NOT_REPORTED;
  const other = cc.concurrent_change === true ? " · somebody else changed the settings in use meanwhile (not this try; both are checked again before it is used)" : "";
  return `tried on the test cases · ${own}${other}`;
}

/** The self-heal isolation line: never a live patch; this check's own writes; another session's changes are named. */
export function isolationText(iso: Pick<LearningHealthIsolation, "live_patch_applied" | "live_state_unchanged" | "authority_unchanged" | "concurrent_change" | "own_writes"> | null | undefined): string {
  if (!iso) return NOT_REPORTED;
  const own = iso.own_writes == null ? `what the check stored: ${NOT_REPORTED}` : Object.keys(iso.own_writes).length ? `the check stored: ${Object.keys(iso.own_writes).map((k) => humanize(k).toLowerCase()).join(", ")}` : "the check stored nothing";
  const parts = [iso.live_patch_applied ? "THE VERSION IN USE WAS CHANGED" : "the version in use was not changed by the check", own, iso.live_state_unchanged ? "settings in use as before" : "settings in use are different now", iso.authority_unchanged ? "permissions as before" : "permissions are different now"];
  if (iso.concurrent_change) parts.push("somebody else changed settings or permissions meanwhile (not this check)");
  return parts.join(" · ");
}

export function originText(origin: string | null | undefined): string {
  if (origin === "self_heal") return "repair proposed by the system; another person must check it";
  if (origin === "memory") return "seeded from a memory proposal";
  if (origin === "human") return "human proposal";
  return NOT_REPORTED;
}

/** HELD proposals a new proposal of this kind and target may correct (correction lineage). */
export function correctable(list: LearningProposalOut[], kind: string, target: string): LearningProposalOut[] {
  return list.filter((p) => p.status === "HELD" && p.kind === kind && p.target_key === target);
}

export function incidentTone(incident: string | null | undefined): Tone {
  return incident === "HEALTHY" || incident === "CLOSED" ? "ok" : incident === "REPAIR_PROPOSED" ? "warn" : incident === "OPEN" ? "bad" : "idle";
}
