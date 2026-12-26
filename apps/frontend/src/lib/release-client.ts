/** Mission 45: the named people of a release, their checks and its one trial (/sandbox/v1/platform/releases). */
import type { ReleaseGateDecisionIn, ReleaseFinishIn, ReleaseObservationIn, ReleaseRecord, ReleaseRecordIn, ReleaseRecordList } from "../contracts/generated";
import { intentKey, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

registerErrorText({
  THREE_PEOPLE_REQUIRED: "The builder and the two people who check must be three different people.",
  NOT_YOUR_CHECK: "This belongs to another person of this release.",
  NO_MANIFEST: "This installation does not know its own build, so nobody can decide about it. Start it with a release manifest.",
  ORDER: "The check on the test server comes first.",
  ALREADY_USED: "This evidence was used for a decision already. Each check needs its own.",
  RELEASE_NOT_CLEARED: "Something is still missing for the trial. The list says what.",
  NOTHING_OBSERVED: "Record first what was seen on trial, and where.",
});

const send = (path: string, body: unknown) => sandboxPost<ReleaseRecord>(`platform/releases${path}`, body, intentKey("release"));

export const releaseApi = {
  list: () => sandboxGet<ReleaseRecordList>("platform/releases"),
  record: (b: ReleaseRecordIn) => send("", b),
  decide: (id: string, b: ReleaseGateDecisionIn) => send(`/${seg(id)}/decisions`, b),
  start: (id: string, reason: string) => send(`/${seg(id)}/canary`, { reason }),
  observe: (id: string, b: ReleaseObservationIn) => send(`/${seg(id)}/observations`, b),
  finish: (id: string, b: ReleaseFinishIn) => send(`/${seg(id)}/finish`, b),
};

/** The digest of a file, made in the browser. The file itself is not sent anywhere. */
export async function fileDigest(f: Blob): Promise<string> {
  const d = await crypto.subtle.digest("SHA-256", await f.arrayBuffer());
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
