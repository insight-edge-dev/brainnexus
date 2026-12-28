/** Mission 45: the overview and the activity history: reads and the words for their figures. */
import type { ActivityList, CommandOverviewOut, UniverseOut } from "../contracts/generated";
import { platformLabel } from "./format";
import { qs } from "./multiclient-client";
import { sandboxGet } from "./sandbox-client";
import type { PeriodDays } from "./view-choice";

export const commandApi = {
  overview: (q: { days: PeriodDays; tenant_id?: string | null; brand_id?: string | null }) => sandboxGet<CommandOverviewOut>(`command-overview${qs(q)}`),
  universe: (q: { days: PeriodDays; tenant_id?: string | null; brand_id?: string | null; channel?: string | null }) => sandboxGet<UniverseOut>(`universe${qs(q)}`),
  activity: (q: { days: number; tenant_id?: string | null; actor?: string | null; limit: number; offset: number; technical?: boolean }) => sandboxGet<ActivityList>(`activity${qs(q)}`),
};

export const platformName = (p: string): string => (p === "google" ? "Google" : platformLabel(p));

/** "3 running · 1 stopped": only what there is. */
export const countLine = (parts: [number, string][]): string => parts.filter(([n]) => n > 0).map(([n, w]) => `${n} ${w}`).join(" · ");

/** A stand-in is never counted silently as made content. */
export const testNote = (n: number): string | undefined => (n ? `${n} ${n === 1 ? "is a test piece" : "are test pieces"}` : undefined);

/** A share changes in points, not in percent of a percentage. */
export function shareChange(now: number | null, before: number | null): { direction: "up" | "down" | "flat"; text: string } | null {
  if (now === null || before === null) return null;
  const d = Math.round((now - before) * 10) / 10;
  if (d === 0) return { direction: "flat", text: "as in the period before" };
  return { direction: d > 0 ? "up" : "down", text: `${d > 0 ? "+" : "−"}${Math.abs(d)} points on the period before` };
}

/** Where an action of the history belongs, in words. What is not named here keeps its own words. */
const ACTIONS: Record<string, string> = {
  "approval.decided": "Decided on a piece", "approval.decision_refused": "A decision was refused", "approval.content_revised": "Changed a piece",
  "automation.created": "Set up an automation", "automation.takeover.started": "Took a brand into their own hands", "automation.takeover.released": "Gave a brand back to the automation",
  "automation.owner_toggle_off": "Switched an automation off", "automation.request_accepted": "Accepted a request for an automation",
  "team.member_invited": "Invited a person", "team.invitation_accepted": "Accepted an invitation", "team.invitation_revoked": "Took an invitation back",
  "identity.membership_granted": "Gave a person access", "identity.membership_removed": "Took a person's access away", "identity.membership_roles_changed": "Changed what a person may do", "identity.account_status_changed": "Changed an account",
  "auth.login": "Signed in", "session.deleted": "Signed out", "auth.actor_sessions_revoked": "Signed a person out everywhere",
  "platform.incident_acknowledged": "Acknowledged an incident", "platform.plan_saved": "Saved a plan", "owner_decision.recorded": "Recorded a decision of the owner",
  "memory.reviewed": "Reviewed what the brand memory learned", "memory.revoked": "Removed something from the brand memory", "memory.ingested": "Added something to the brand memory",
  "account.created": "Added an account", "connection.created": "Prepared a connection", "publication.reserved": "Prepared a publication", "search_terms.changed": "Changed the search terms",
  "work.stopped": "Stopped work", "work.resumed": "Let stopped work go on", "work.assigned": "Gave work to a person", "work.accept": "Accepted work", "work.done": "Finished work that was given to them", "work.return": "Gave work back",
  "content.piece.taken": "Took over a piece", "content.piece.edited": "Changed the words of a piece by hand", "content.piece.reassigned": "Passed a piece on to another person", "content.piece.evidence_added": "Added evidence to a piece", "content.piece.handed_back": "Handed a piece back",
  "brand.places.changed": "Changed how many pieces are made at the same time", "brand.places.ended": "Went back to the client's own number of pieces at the same time",
  "guardian.incident_opened": "Opened an incident", "guardian.incident_work_stopped": "Stopped work because of an incident", "guardian.incident_note": "Added a note to an incident", "guardian.incident_repaired": "Reported a repair", "guardian.incident_repair_refused": "Refused a repair", "guardian.incident_work_released": "Let work go on after an incident", "guardian.incident_closed": "Checked a repair and closed the incident",
};
export const actionText = (action: string): string => ACTIONS[action] ?? ((w: string) => w.charAt(0).toUpperCase() + w.slice(1))(action.replace(/^platform\./, "").replace(/[._-]+/g, " "));

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function bucketLabel(iso: string, bucket: "hour" | "day"): string {
  const d = new Date(iso);
  const day = `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
  return bucket === "day" ? day : `${day}, ${String(d.getUTCHours()).padStart(2, "0")}:00`;
}
