/**
 * Mission 44 (owner requirement, beyond RC4): what a file or a piece is, and whether it may be published, in the words every
 * page uses. The backend decides both from its records (`media_status`); nothing here guesses. A file that a page only knows
 * as synthetic is a test fixture; one it knows nothing about has an unknown origin and is never shown as real.
 */
import type { MediaStatus } from "../contracts/generated";
import { formatUtc } from "./format";

export type MediaOrigin = MediaStatus["origin"];
export type MediaRelease = MediaStatus["release"];

export const ORIGIN: Record<MediaOrigin, { label: string; title: string }> = {
  TEST_FIXTURE: { label: "TEST FIXTURE", title: "A stand-in made for testing. It is not AI output and can never be published." },
  REAL_AI_GENERATED: { label: "REAL AI GENERATED", title: "Every ordered part was made by a real AI provider, with a receipt." },
  OWN_RENDER: { label: "OWN RENDER", title: "Made by this system alone from approved data, without an AI part." },
  UPLOADED: { label: "UPLOADED", title: "A person of the client added this file." },
  UNKNOWN: { label: "ORIGIN UNKNOWN", title: "The records do not say how it was made. It is never counted as real." },
};

export const ORIGIN_OPTIONS: readonly [string, string][] = [
  ["", "All"],
  ["REAL_AI_GENERATED", "Real AI generated"],
  ["OWN_RENDER", "Own render"],
  ["UPLOADED", "Uploaded"],
  ["TEST_FIXTURE", "Test fixture"],
  ["UNKNOWN", "Origin unknown"],
];
export const RELEASE_OPTIONS: readonly [string, string][] = [
  ["", "All"],
  ["APPROVED_FOR_PUBLICATION", "Approved for publication"],
  ["NOT_APPROVED", "Not approved for publication"],
];

/** Anything a page shows as media: with the backend's answer, or only with what it knows about it. */
export interface HasStatus {
  media_status?: MediaStatus | null;
  synthetic?: boolean | null;
  /** How many files a piece has; 0: there is nothing yet that could have an origin. */
  asset_count?: number | null;
}

/** A piece of a real run without any file: neither a test fixture nor of unknown origin. */
export const hasNoFile = (x: HasStatus): boolean => !x.media_status && x.asset_count === 0 && x.synthetic === false;

const plain = (origin: MediaOrigin): MediaStatus => ({
  origin, release: "NOT_APPROVED", reason: ORIGIN[origin].title, code: null, rehearsed: false, development_test: false, approved_by: null, approved_at: null,
});

export function statusOf(x: HasStatus): MediaStatus {
  return x.media_status ?? plain(x.synthetic === true ? "TEST_FIXTURE" : "UNKNOWN");
}

export function isFixture(x: HasStatus): boolean {
  return statusOf(x).origin === "TEST_FIXTURE";
}

/** The second badge: approved for publication with who and when, a rehearsal, or not approved. */
export function releaseText(s: MediaStatus): string {
  if (s.release === "APPROVED_FOR_PUBLICATION") return `APPROVED FOR PUBLICATION${s.approved_by ? ` by ${s.approved_by}` : ""}${s.approved_at ? `, ${formatUtc(s.approved_at)}` : ""}`;
  if (s.rehearsed) return "Approved in the rehearsal";
  return s.development_test ? "Development test, not approved for publication" : "Not approved for publication";
}

/** "TEST FIXTURE" in the name of a file that leaves the application. */
export function downloadName(name: string, x: HasStatus): string {
  return isFixture(x) && !name.startsWith("TEST-FIXTURE_") ? `TEST-FIXTURE_${name}` : name;
}

const LIFECYCLE: Record<string, string> = { awaiting_approval: "REVIEW REQUIRED", approved: "APPROVED", scheduled: "SCHEDULED", published: "PUBLISHED", failed: "FAILED", held: "HELD" };

/** The owner's words for where a piece stands; the steps in between keep the backend's own label. */
export function lifecycleText(status: string, label?: string | null): string {
  return LIFECYCLE[status] ?? label ?? status;
}
