/** Who may decide about the pieces that wait for an approval (Mission 45): the server says it with the overview; the pages
 *  only put it into words. The role is named, never a person. */
import type { Deciding } from "../contracts/generated";
import { roleText } from "./role-names";

const roles = (d: Deciding) => d.roles.map(roleText).join(" or ");

/** The words behind the number of waiting pieces. */
export const waitingLabel = (d: Deciding) => (d.may_decide ? "to decide" : "wait for an approver");

/** Who can, for somebody whose account may not. `team`: whose people they are ("your team", "the client's team"). */
export const whoDecides = (d: Deciding, team: string): string => `Your account cannot decide these. ${whoCan(d, team)}`;

export function whoCan(d: Deciding, team: string): string {
  const base = `A person with the role ${roles(d)} can.`;
  if (d.people === null) return base;
  if (d.people === 0) return `${base} Nobody in ${team} has it yet; an administrator of the client gives it under People & Access.`;
  return `${base} ${d.people === 1 ? "One person" : `${d.people} people`} in ${team} ${d.people === 1 ? "has" : "have"} it.`;
}

/** Why the server would refuse this person to decide; it says so with the answer and checks it again when they decide. */
export const WHY_NOT_DECIDE: Record<string, string> = {
  ROLE: "Your account cannot decide about this",
  OTHER_PROPERTY: "You work for one property, and this is not only about that property: somebody who works for the whole brand decides about it",
  OWN_WORK: "You made this or asked for it: another approver decides about it",
  TAKEN_OVER: "A person has taken over this piece; it is decided after it was handed back",
  SIGNED: "You have signed this version; another person is still needed",
  NO_ACCOUNT: "Approving this for publication needs a person signed in with an account of their own",
};
