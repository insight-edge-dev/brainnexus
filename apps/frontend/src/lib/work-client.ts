/** Mission 45: stops, one piece in the hands of a person, decisions, who has what, and where all work is (/sandbox/v1/work). */
import type {
  AgencyFigures, AgentFactoryResult, AnswerIn, AssignIn, AssignmentList, AssignmentView, BrandPlaces, ChannelProfileOut, DecisionCard, EditIn, EvidenceIn, GuardianIncident, GuardianIncidentDetail, GuardianIncidentList, HandBackIn, HoldList, IncidentIn, IncidentRepairIn, MapNode, MeasuredReviewIn, PassOnIn,
  PieceControlOut, PlacesEndIn, ProfileDecisionIn, ProfileIn, ResellerBoard, ResellerClientEndIn, ResellerClientIn, ResellerIn, ResellerLogos, ResellerLookIn, RoleChangeBoard, RoleChangeEndIn, RoleChangeIn, StopEnded, StopIn, StopPreview, TakeIn, WorkTimelineOut, WorkMapOut, WorkStop, WorkStopList,
} from "../contracts/generated";
import { intentKey, qs, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

registerErrorText({
  WORK_PAUSED: "This work is stopped at the moment. A platform administrator can let it go on.",
  ALREADY_STOPPED: "This is stopped already.",
  PAUSE_ENDED: "This stop has ended already.",
  INCIDENT_HOLDS_THE_STOP: "This stop belongs to an incident. It ends on the page of the incident.",
  CONFIRMATION_REQUIRED: "Type the word exactly as shown to confirm.",
  PIECE_TAKEN_OVER: "A person has taken over this piece. It goes on after it was handed back.",
  ALREADY_TAKEN_OVER: "Somebody else has taken over this piece. Reload the page to see who.",
  NOT_TAKEN_OVER: "Take over the piece first.",
  NOT_THE_HOLDER: "Only the person who has the piece can do this.",
  PIECE_NOT_FINISHED: "This piece is still being made. Its words can be changed when it is finished.",
  CONTENT_UNCHANGED: "You have not changed anything.",
  WORDS_REFUSED: "These words break a rule. Change what is named here.",
  RUN_BUSY: "The automation finishes one step at this moment. Try again in a minute.",
  ALREADY_PUBLISHED: "This piece is out already. It is corrected, not edited.",
  PIECE_ENDED: "The work on this piece has ended.",
  PERSON_NOT_AVAILABLE: "This person cannot take it: they are not an active member of the team with the needed role.",
  ASSIGNMENT_CHANGED: "Somebody else changed this in the meantime. Reload the page.",
  ALREADY_ASSIGNED: "This person has it already.",
  ROLE_STILL_NEEDED: "Work still depends on this role. It stays until that work was moved.",
  ROLE_CHANGE_OPEN: "There is a change for this role already.",
  ROLE_CHANGE_MOVED_ON: "Somebody else changed this in the meantime. Reload the page.",
  RESELLER_NAME_TAKEN: "A reseller with this name is recorded already.",
  RESELLER_LOOK_MOVED_ON: "Somebody else changed this look in the meantime. Reload the page.",
  RESELLER_CLIENT_ENDED: "This was ended already. Reload the page.",
  CLIENT_HAS_RESELLER: "This client belongs to a reseller in that time. End that first, or choose other days.",
  LOOK_NAMES_ANOTHER_CLIENT: "This is the name of another client. Its people would read it.",
  NOT_YOURS: "Only the person who has it can answer.",
  WRONG_STATE: "The incident is in another state by now. Reload the page.",
  INCIDENT_CLOSED: "A closed incident does not change.",
  CONTENT_VERSION_CONFLICT: "The piece changed after you opened this page. Look at it again before you decide.",
  APPROVAL_REVOKED: "This request was withdrawn. The current version has its own request.",
  OUTCOME_UNCLEAR: "Nobody knows yet what became of an order for this piece. It can be stopped, or go on when that is settled.",
  LINK_NOT_APPROVED: "Only pages the brand has approved can be linked.",
  DECISION_OPEN: "The version before still waits for a decision. Reload the page to see it.",
  TWO_PEOPLE_NEEDED: "Name two different people who can get the channel back.",
});

const key = () => intentKey("work");
const at = (tenant: string | null) => qs({ tenant_id: tenant });

/** One place on the path. Everything but the client is optional; "-" is work for which nothing is recorded on that level. */
export type Place = Partial<Record<"subject" | "client" | "brand" | "property" | "platform" | "role" | "automation" | "piece", string>>;
const PARAM: Record<keyof Place, string> = { subject: "subject", client: "tenant_id", brand: "brand_id", property: "property_id", platform: "platform", role: "role", automation: "automation_id", piece: "content_id" };
export const PLACES = Object.keys(PARAM) as (keyof Place)[];

export const workApi = {
  stops: () => sandboxGet<WorkStopList>("work/stops"),
  stopPreview: (b: Pick<StopIn, "level" | "tenant_id" | "brand_id">) => sandboxGet<StopPreview>(`work/stops/preview${qs({ level: b.level, tenant_id: b.tenant_id, brand_id: b.brand_id })}`),
  stop: (b: StopIn) => sandboxPost<WorkStop>("work/stops", b, key()),
  endStop: (id: string, reason: string) => sandboxPost<StopEnded>(`work/stops/${seg(id)}/end`, { reason }, key()),
  piece: (id: string, tenant: string | null) => sandboxGet<PieceControlOut>(`work/pieces/${seg(id)}${at(tenant)}`),
  take: (id: string, b: TakeIn) => sandboxPost<PieceControlOut>(`work/pieces/${seg(id)}/take`, b, key()),
  edit: (id: string, b: EditIn) => sandboxPost<PieceControlOut>(`work/pieces/${seg(id)}/edit`, b, key()),
  passOn: (id: string, b: PassOnIn) => sandboxPost<PieceControlOut>(`work/pieces/${seg(id)}/reassign`, b, key()),
  addEvidence: (id: string, b: EvidenceIn) => sandboxPost<PieceControlOut>(`work/pieces/${seg(id)}/evidence`, b, key()),
  handBack: (id: string, b: HandBackIn) => sandboxPost<PieceControlOut>(`work/pieces/${seg(id)}/hand-back`, b, key()),
  channelProfile: (account: string) => sandboxGet<ChannelProfileOut>(`accounts/${seg(account)}/profile`),
  writeProfile: (account: string, b: ProfileIn) => sandboxPost<ChannelProfileOut>(`accounts/${seg(account)}/profile`, b, key()),
  decideProfile: (account: string, b: ProfileDecisionIn) => sandboxPost<ChannelProfileOut>(`accounts/${seg(account)}/profile/decision`, b, key()),
  decision: (id: string, tenant: string | null) => sandboxGet<DecisionCard>(`work/decisions/${seg(id)}${at(tenant)}`),
  map: (p: Place) => sandboxGet<WorkMapOut>(`work/map${qs(Object.fromEntries(PLACES.map((k) => [PARAM[k], p[k]])))}`),
  holds: (tenant: string | null, brand?: string) => sandboxGet<HoldList>(`work/holds${qs({ tenant_id: tenant, brand_id: brand })}`),
  timeline: (days: number, tenant: string | null) => sandboxGet<WorkTimelineOut>(`work/timeline${qs({ days, tenant_id: tenant })}`),
  mine: () => sandboxGet<AssignmentList>("work/assignments/mine"),
  who: (kind: AssignIn["kind"], ref: string, tenant: string | null) => sandboxGet<AssignmentView>(`work/assignments${qs({ kind, ref, tenant_id: tenant })}`),
  assign: (b: AssignIn, tenant: string | null) => sandboxPost<AssignmentView>(`work/assignments${at(tenant)}`, b, key()),
  answer: (b: AnswerIn, tenant: string | null) => sandboxPost<AssignmentView>(`work/assignments/answer${at(tenant)}`, b, key()),
  figures: () => sandboxGet<AgencyFigures>("work/figures"),
  incidents: (state: "all" | "unfinished" | "closed", tenant: string | null) => sandboxGet<GuardianIncidentList>(`guardian/incidents${qs({ state, tenant_id: tenant })}`),
  incident: (id: string, tenant: string | null) => sandboxGet<GuardianIncidentDetail>(`guardian/incidents/${seg(id)}${at(tenant)}`),
  places: (brand: string, hours: number) => sandboxGet<BrandPlaces>(`factory/places${qs({ brand_id: brand, hours })}`),
  checkPlaces: (b: MeasuredReviewIn) => sandboxPost<AgentFactoryResult>("factory/measured", b, key()),
  endPlaces: (b: PlacesEndIn) => sandboxPost<BrandPlaces>("factory/places/end", b, key()),
  roleChanges: (role: string | null, to: string | null) => sandboxGet<RoleChangeBoard>(`platform/role-changes${qs({ role_id: role, successor_id: to })}`),
  changeRole: (b: RoleChangeIn) => sandboxPost<RoleChangeBoard>("platform/role-changes", b, key()),
  endRoleChange: (id: string, b: RoleChangeEndIn) => sandboxPost<RoleChangeBoard>(`platform/role-changes/${seg(id)}/events`, b, key()),
  resellers: () => sandboxGet<ResellerBoard>("platform/resellers"),
  recordReseller: (b: ResellerIn) => sandboxPost<ResellerBoard>("platform/resellers", b, key()),
  resellerLogos: (id: string) => sandboxGet<ResellerLogos>(`platform/resellers/${seg(id)}/logos`),
  setResellerLook: (id: string, b: ResellerLookIn) => sandboxPost<ResellerBoard>(`platform/resellers/${seg(id)}/looks`, b, key()),
  assignResellerClient: (id: string, b: ResellerClientIn) => sandboxPost<ResellerBoard>(`platform/resellers/${seg(id)}/clients`, b, key()),
  endResellerClient: (id: string, assignment: string, b: ResellerClientEndIn) => sandboxPost<ResellerBoard>(`platform/resellers/${seg(id)}/clients/${seg(assignment)}/end`, b, key()),
  openIncident: (b: IncidentIn) => sandboxPost<GuardianIncident>("guardian/incidents", b, key()),
  incidentStep: (i: Pick<GuardianIncident, "incident_id" | "tenant_id">, step: "freeze" | "release" | "notes" | "refuse-repair" | "close", reason: string) =>
    sandboxPost<GuardianIncident>(`guardian/incidents/${seg(i.incident_id)}/${step}`, { tenant_id: i.tenant_id, reason }, key()),
  repairIncident: (i: Pick<GuardianIncident, "incident_id" | "tenant_id">, b: Omit<IncidentRepairIn, "tenant_id">) =>
    sandboxPost<GuardianIncident>(`guardian/incidents/${seg(i.incident_id)}/repair`, { ...b, tenant_id: i.tenant_id }, key()),
};

export type WorkState = MapNode["state"];
export const STATE_WORD: Record<WorkState, string> = {
  stopped: "Stopped", wrong: "Something failed", unknown: "Not known", person: "Needs a person", decision: "Waits for a decision", working: "At work", ok: "In order", empty: "Nothing recorded",
};
export const STATE_TONE: Record<WorkState, string> = {
  stopped: "badge-bad", wrong: "badge-bad", unknown: "badge-warn", person: "badge-warn", decision: "badge-info", working: "badge-info", ok: "badge-ok", empty: "badge-neutral",
};
export const LEVEL_WORD: Record<MapNode["level"], string> = { agency: "Agency", subject: "Subject", client: "Client", brand: "Brand", property: "Property", platform: "Platform", role: "Role", automation: "Automation", piece: "Piece" };
export const LEVELS_WORD: Record<MapNode["level"], string> = { agency: "Agency", subject: "Subjects", client: "Clients", brand: "Brands", property: "Properties", platform: "Platforms", role: "Roles in charge", automation: "Automations", piece: "Pieces" };

/** Where a click on a step of the path or on an entry of the list leads. */
export function placeAt(path: { level: string; id: string }[], next?: { level: string; id: string }): Place {
  const out: Place = {};
  for (const s of next ? [...path, next] : path) if (s.level !== "agency") out[s.level as keyof Place] = s.id;
  return out;
}
export function placeQuery(p: Place): string {
  return qs(Object.fromEntries(PLACES.map((k) => [k, p[k]])));
}
export function placeFrom(q: { get: (k: string) => string | null }): Place {
  const out = Object.fromEntries(PLACES.map((k) => [k, q.get(k)] as const).filter(([, v]) => v)) as Place;
  const tenant = q.get("tenant"); // the pages about one brand name the client this way (lib/client-read.ts)
  return tenant && !out.client ? { ...out, client: tenant } : out;
}
/** For the platform team a place begins with a subject, a platform or a client. An address that names a brand alone (from another page) says
    nothing. Everybody else begins at their own client, so a subject in the address says nothing to them. */
export const placeOf = (p: Place, admin: boolean): Place =>
  !admin ? { ...p, subject: undefined } : p.client ? p : { subject: p.subject, platform: p.platform };

/** "2 h", "3 days": how long something waits. */
export const waitText = (hours: number): string => (hours < 1 ? "less than an hour" : hours < 48 ? `${hours} h` : `${Math.floor(hours / 24)} days`);
/** A value of a date-time field as the moment it means here, or null while it is empty. */
export const momentOf = (local: string): string | null => (local && !Number.isNaN(new Date(local).getTime()) ? new Date(local).toISOString() : null);
/** A day and time field shows local time. */
export const localText = (iso: string | null): string => (iso ? new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" }) : "");

/** The page of one request for a decision; a platform administrator's link names the client. */
export const decisionHref = (approvalId: string, tenant: string | null): string => `/approvals/${encodeURIComponent(approvalId)}${qs({ client: tenant })}`;
