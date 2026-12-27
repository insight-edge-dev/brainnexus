/**
 * Mission 45: stops, takeover, decisions, holds and the map of the work for the hermetic pages. Shapes follow the models of
 * apps/backend/src/brain_nexus/sandbox/{work_control,piece_control,work_map,brand_places}_router.py. Synthetic test
 * fixtures, not evidence of any backend behaviour.
 */
export const WT = "2026-12-27T04:00:00.000Z";
export const PIECE = "pr-0b0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a10";
const A = "fx-client-a";
const B = "fx-brand-a";

export const zero = { approved: 0, decision: 0, ended: 0, person: 0, published: 0, scheduled: 0, silent: 0, working: 0, wrong: 0 };
export const node = (level: string, id: string, label: string, state = "ok", counts: Record<string, number> = {}, over: Record<string, unknown> = {}) => ({ counts: { ...zero, ...counts }, id, label, last_news: WT, level, state, status: null, ...over });
export const map = (over: Record<string, unknown> = {}) => ({
  advice: { headline: "Nothing needs you", may_go_on: true, text: "" }, below: "client", children: [], complete: true, counts: zero, last_news: null, level: "agency", money: null, basis: null, path: [{ id: "agency", label: "All clients", level: "agency" }],
  piece: null, plan: null, platforms: [], read_at: WT, state: "empty", stop: null, streams: null, subjects: null, alerts: { items: [], serious: 0, total: 0 }, ...over,
});
export const stream = (key: string, label: string, over: Record<string, unknown> = {}) => ({ figures: null, found: 0, key, label, meaning: `Fixture meaning of ${label}`, open: 0, pieces: 0, practice: 0, published: 0, why: "No research has found an opportunity of this kind.", ...over });
export const mapAlert = (over: Record<string, unknown> = {}) => ({ action: "", at: WT, brand_id: null, client_name: "Fixture Client B", detail: "Fixture detail of the alert.", kind: "alert", link: null, ref: "00000000-0000-4000-8000-000000000801", seen: false, severity: "critical", state: "open", tenant_id: "fx-client-b", title: "Fixture alert", ...over });

export const noStops = (may_stop = false) => ({ active: [], may_stop, on_the_server: [], recent: [] });
export const stopOf = (over: Record<string, unknown> = {}) => ({
  affected: { publications: 0, running: 1, schedules: 2, waiting: 3 }, brand_id: null, brand_name: null, client_message: null, client_name: "Fixture Client A", key: A, level: "tenant", may_end: true, pause_id: "00000000-0000-4000-8000-000000000501",
  paused_at: WT, paused_by: "fx-admin", reason: "Fixture reason of the stop", ref: null, resume_reason: null, resumed_at: null, resumed_by: null, tenant_id: A, ...over,
});

const no = (reason: string | null = null) => ({ allowed: false, reason });
export const yes = { allowed: true, reason: null };
export const piece = (over: Record<string, unknown> = {}) => ({
  actions: { edit: no(), evidence: no(), hand_back: no(), reassign: no(), take: yes }, active: false, brand_id: B, content_id: PIECE, edited: false, events: [], fence: 0, holder: null, holder_name: null, limits: { call_to_action: 120, text: 5000, title: 120 }, mine: false, people: [],
  reason: null, since: null, tenant_id: A, unclear: null, version: 1, words: { call_to_action: "Read more", text: "Three rules for a budget.", title: "Budgeting basics (fixture)" }, ...over,
});

export const person = (actor_id: string, name: string) => ({ actor_id, name, roles: null });
export const given = (over: Record<string, unknown> = {}) => ({
  accepted_at: null, assigned_at: WT, assigned_by: "fx-admin", assignee: "fx-approver", assignee_name: "Fixture Approver", assignment_id: "00000000-0000-4000-8000-000000000601", brand_id: B, due_at: null, end_reason: null, ended_at: null, ended_by: null,
  kind: "approval", note: null, outcome: null, ref: "fx-approval-c1", tenant_id: A, ...over,
});
export const who = (kind: string, ref: string, current: unknown = null, people = [person("fx-approver", "Fixture Approver"), person("fx-second", "Fixture Second")], same_subject: unknown[] = []) => ({ current, history: [], kind, people, ref, same_subject });

const option = (key: string, label: string, allowed = true, reason: string | null = null) => ({ allowed, effect: `Effect of: ${label}`, key, label, reason, undo: `Undo of: ${label}` });
export const decision = (over: Record<string, unknown> = {}) => ({
  approval_id: "fx-approval-c1", bound_to: { asset_hash: "a".repeat(64), brand: "Fixture Brand A", changed_since: null, client: "Fixture Client A", files: 3, piece_version: 1, property: null, version: 1 }, content_id: PIECE,
  deadline: { assigned: null, expires_at: "2026-12-29T04:00:00.000Z", planned_for: null }, decided_by: null, earlier: [], effect: "Exactly this version may be used.",
  evidence: [{ detail: "2 slides", key: "package", label: "The piece is complete", link: null, state: "ok" }, { detail: "Nobody has checked the claims.", key: "claims", label: "Claims", link: null, state: "unknown" }],
  for_publication: false, group: "content", note: null, now: { detail: "Waiting for an independent person.", label: "Awaiting approval" }, nothing_happened: "Nothing has been posted or started by this page.",
  options: [option("approve", "Approve"), option("approve_for_publication", "Approve for publication", false, "It contains test material."), option("request_revision", "Ask for a new version"), option("reject", "Reject"), option("wait", "Wait")],
  owner: { assignment: null, people: [person("fx-approver", "Fixture Approver")] }, recommendation: { because: ["Nobody has checked the claims."], headline: "Look at the piece before you decide", option: "look" }, requested_at: WT, requested_by: "fx-editor",
  risk: { because: ["It is not posted by the approval."], level: "medium" }, signatures: { have: 0, missing: [], needed: 1 }, state: "open", state_reason: "It waits for an independent person.", tenant_id: A, title: "Budgeting basics (fixture)", uncertainty: ["How it will be received is not reported."], worst: "unknown", ...over,
});

export const hold = (over: Record<string, unknown> = {}) => ({
  assignment: null, brand_id: B, brand_name: "Fixture Brand A", client_name: "Fixture Client A", content_id: PIECE, hours: 50, label: "Held", reason: "The evidence for one claim is missing.", required_action: "a person resolves the hold", since: WT, status: "held", tenant_id: A, title: "Budgeting basics (fixture)", ...over,
});

export const incident = (over: Record<string, unknown> = {}) => ({
  alert_id: null, brand_id: null, cause: null, close_note: null, closed_at: null, closed_by: null, incident_id: "00000000-0000-4000-8000-000000000701", opened_at: WT, opened_by: "fx-second", pause_ref: null, repair: null, repair_proof: null, repaired_at: null, repaired_by: null,
  scope_key: A, scope_level: "tenant", scope_name: "Fixture Client A", severity: "critical", state: "open", tenant_id: A, title: "Fixture images fail", what_happened: "Every image order of this client failed.", work_stopped: false, ...over,
});
export const happened = (part: string, event: string, over: Record<string, unknown> = {}) => ({ actor: "fx-second", at: WT, brand_id: null, by_program: false, client_name: "Fixture Client A", event, link: null, note: "", part, ref: "fx-ref", severity: "info", tenant_id: A, title: "Fixture entry", ...over });

const figure = (key: string, label: string, value: number | null, href: string, needs_somebody = false) => ({ href, key, label, meaning: `Fixture meaning of ${label}`, needs_somebody, value });
export const figures = (over: Record<string, unknown> = {}) => ({ clients: 2, complete: false, figures: [figure("running", "Work running now", 1, "/operations"), figure("stopped", "Failed or on hold", 2, "/content?status=failed&status=held", true), figure("published", "Published", null, "/content?status=published")], read_at: WT, ...over });

const window_ = (h: number, over: Record<string, number> = {}) => ({ arrivals: 0, backlog_end: 0, completed: 0, failed: 0, minutes: 60, sla_misses: 0, window_start: `2026-12-27T0${h}:00:00.000Z`, workers: 1, ...over });
export const places = (over: Record<string, unknown> = {}) => ({ brand_id: B, client_limit: 3, current: null, earlier: [], hours: 24, in_force: 3, per_place_hour: null, running: 0, waiting: 0, windows: [window_(1), window_(2)], ...over });
export const busyWindows = [window_(1, { arrivals: 4, backlog_end: 3, completed: 1 }), window_(2, { arrivals: 2, backlog_end: 4, completed: 1, sla_misses: 2 })];

/** What a client without any stop, hold or takeover answers. */
export const workGets = (): Record<string, unknown> => ({
  "work/stops": noStops(), "work/assignments/mine": { items: [] }, "work/holds": { complete: true, items: [], total: 0 }, "work/map": map(), "work/figures": figures(), "work/timeline": { days: 7, items: [], more: false, read_at: WT },
  [`work/pieces/${PIECE}`]: piece(), "work/assignments": who("hold", PIECE), "guardian/incidents": { items: [] }, "factory/places": places(),
});
