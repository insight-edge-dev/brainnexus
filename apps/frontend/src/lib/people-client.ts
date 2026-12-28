/**
 * Accounts of people at the sign-in service, made and changed by the application (Mission 47, PROPOSED ADR-0086):
 * GET /clients/{tenant_id}/sign-in-service · POST …/team/{actor_id}/roles · GET|POST …/team/{actor_id}/sign-in · GET …/people-activity.
 * A one-time password is in one answer only (Cache-Control: no-store). It is shown once, never stored by the browser and never asked for again.
 */
import type { PeopleActivityList, RolesOut, SignInAction, SignInResult, SignInService, SignInState } from "../contracts/generated";
import { intentKey, qs, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type { PeopleActivityList, SignInResult, SignInService, SignInState };

export const peopleApi = {
  service: (tenantId: string) => sandboxGet<SignInService>(`clients/${seg(tenantId)}/sign-in-service`),
  setRoles: (tenantId: string, actorId: string, roles: string[], expectedVersion: number) =>
    sandboxPost<RolesOut>(`clients/${seg(tenantId)}/team/${seg(actorId)}/roles`, { roles, expected_version: expectedVersion }, intentKey("roles")),
  signIn: (tenantId: string, actorId: string) => sandboxGet<SignInState>(`clients/${seg(tenantId)}/team/${seg(actorId)}/sign-in`),
  act: (tenantId: string, actorId: string, body: SignInAction) => sandboxPost<SignInResult>(`clients/${seg(tenantId)}/team/${seg(actorId)}/sign-in`, body, intentKey("sign-in")),
  activity: (tenantId: string, p: { limit: number; offset: number }) => sandboxGet<PeopleActivityList>(`clients/${seg(tenantId)}/people-activity${qs(p)}`),
};

const DID: Record<string, string> = {
  "team.member_invited": "Invited",
  "team.invitation_accepted": "Invitation accepted",
  "team.invitation_revoked": "Invitation withdrawn",
  "team.member_added": "Added to the team",
  "team.member_updated": "Roles or brands changed",
  "team.member_renamed_self": "Changed their own name",
  "team.member_active": "Access given back",
  "team.member_suspended": "Suspended",
  "team.member_removed": "Removed",
  "team.access_changed": "Access to brands and pages changed",
  "team.access_withdrawn": "Access to a brand or page taken away",
  "team.manage": "Team changed",
  "identity.membership_granted": "Access given",
  "identity.membership_roles_changed": "Roles changed",
  "identity.membership_removed": "Access taken away",
  "identity.account_status_changed": "Account status changed",
  "identity.sign_in_account_changed": "Sign-in service brought in line",
  "identity.sign_in_account_failed": "Sign-in service did not answer or refused",
  "identity.sign_in_renewal_started": "New sign-in started, signed out everywhere",
  "identity.sign_in_renewed": "New sign-in given",
  "identity.platform_admin_bootstrapped": "First platform administrator made",
  "identity.platform_admin_requested": "A further platform administrator asked for",
  "identity.platform_admin_confirmed": "Platform administrator confirmed",
  "identity.platform_admin_refused": "Platform administrator refused",
  "identity.platform_admin_removed": "Platform administrator removed",
  "identity.platform_admin_sessions_ended": "Platform administrator signed out everywhere",
  "client.created": "Client made",
  "client.activated": "Client opened",
  "client.suspended": "Client suspended",
  "client.reactivated": "Client opened again",
  "client.archived": "Client closed",
  "client.updated": "Client details changed",
  "client.exported": "Data of the client exported",
  "client.brand_added": "Brand added",
  "client.brand_updated": "Brand changed",
  "client.plan_changed": "Plan changed",
  "client.limits_changed": "Limits changed",
};
export const didText = (action: string): string => DID[action] ?? action.replace(/^[a-z]+\./, "").replace(/[_.]/g, " ").replace(/^./, (c) => c.toUpperCase());

registerErrorText({
  AGENT_OR_CI_SESSION: "The program was started by an AI or a test. Only a person gives access.",
  SIGN_IN_BY_PLATFORM: "This server sends no e-mail. The platform administrator does this.",
  ADDRESS_NOT_CHECKED: "Somebody has to confirm the e-mail address first. Open “Check sign-in” in the row of this person.",
  ROLE_WITHOUT_SIGN_IN: "The sign-in service of this server does not know one of these roles.",
  EMAIL_REQUIRED: "Write the e-mail address of the person.",
  PERSON_NOT_CHECKED: "Speak with the person first, and tick the box.",
  NO_SIGN_IN: "This person has no sign-in that could be renewed. Suspended people are taken back first.",
  SELF_ADMINISTRATION: "Nobody changes their own access. Another administrator does it.",
  SIGN_IN_NOT_MANAGED: "On this server the accounts of people are made elsewhere.",
});
