/** Mission 47 (PROPOSED ADR-0082): the releases of this server (/sandbox/v1/release-center). The backend decides everything; nothing here installs anything. */
import type { ReleaseAuthorizationIn, ReleaseCandidateOut, ReleaseCenterOut, ReleaseCondition, ReleaseDecisionIn, ReleaseRunOut } from "../contracts/generated";
import { intentKey, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

registerErrorText({
  RELEASE_NEEDS_PEOPLE: "A person orders each release on this server.",
  RELEASE_HELD: "Something is missing for this release. The list says what.",
  RELEASE_OWN_WORK: "You worked on this release yourself. Another person checks and orders it.",
  RELEASE_KIND_NOT_ALLOWED: "A person always decides these kinds of change.",
  RELEASE_INCIDENT_OPEN: "Close the critical incident first.",
  RELEASE_RUN_OPEN: "An installation has not ended yet.",
  RELEASE_REFUSED: "Somebody refused this release. It is never installed.",
  RELEASE_TIMEZONE: "This time zone is not known.",
  RELEASE_NOT_POSSIBLE: "This is not possible now. Load the page again.",
  RELEASE_NOT_A_SERVER: "This exists only on a server.",
  AGENT_OR_CI_SESSION: "Only a signed-in person decides this.",
});

const why = (reason: string) => ({ reason: reason.trim() || null });
const key = () => intentKey("releases");

// The addresses stand whole here: tools/sandbox/rc4_interface_map.py checks that each of them reaches a route.
export const releasesApi = {
  get: () => sandboxGet<ReleaseCenterOut>("release-center"),
  decide: (id: string, b: ReleaseDecisionIn) => sandboxPost<ReleaseCenterOut>(`release-center/releases/${seg(id)}/decision`, b, key()),
  stop: () => sandboxPost<ReleaseCenterOut>("release-center/stop", why(""), key()),
  reopen: (reason: string) => sandboxPost<ReleaseCenterOut>("release-center/reopen", why(reason), key()),
  allow: (b: ReleaseAuthorizationIn) => sandboxPost<ReleaseCenterOut>("release-center/authorization", b, key()),
  end: () => sandboxPost<ReleaseCenterOut>("release-center/authorization/end", why(""), key()),
};

type Tone = "ok" | "warn" | "bad" | "neutral" | "info";
export const STATE: Record<ReleaseCandidateOut["state"], { label: string; tone: Tone }> = {
  ready: { label: "Everything is ready", tone: "ok" },
  waiting: { label: "Waiting for its time", tone: "info" },
  held: { label: "Held", tone: "warn" },
  older: { label: "Replaced by a newer one", tone: "neutral" },
  running: { label: "Being installed", tone: "info" },
  installed: { label: "Installed", tone: "ok" },
  stopped: { label: "Stopped before a change", tone: "warn" },
  went_back: { label: "Went back to the release before", tone: "bad" },
  needs_person: { label: "A person has to look at the server", tone: "bad" },
  settled: { label: "Settled by a person", tone: "neutral" },
};
export const CONDITION: Record<ReleaseCondition["state"], { label: string; tone: Tone }> = {
  ok: { label: "Fits", tone: "ok" },
  missing: { label: "Missing", tone: "warn" },
  failed: { label: "Failed", tone: "bad" },
  waiting: { label: "Waiting", tone: "info" },
  person: { label: "A person decides", tone: "warn" },
};
export const GROUP: Record<ReleaseCondition["group"], string> = { origin: "Where it comes from", checks: "Fixed checks", reviews: "Reviews by AI agents", permission: "Permission" };
export const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;
export const isMoving = (r: ReleaseRunOut) => r.state === "running";

/** 09:30 as minutes of the day, and back. */
export const minutesOf = (t: string): number => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
export const timeOf = (m: number): string => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
