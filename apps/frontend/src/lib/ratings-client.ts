/**
 * Mission 45 (PROPOSED beyond RC4): blind rating of finished pieces (/sandbox/v1/creative/ratings). The backend chooses the
 * piece and keeps the first answer of every person; the score of the machine is not part of what it sends for rating.
 */
import type { RatingIn, RatingNext, RatingStored, RatingSummary } from "../contracts/generated";
import { pieceOf } from "./create-content";
import { words } from "./references-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type { RatingNext, RatingSummary };

const at = "creative/ratings";
export const ratingsApi = {
  next: (brand: string) => sandboxGet<RatingNext>(`${at}/next?brand_id=${encodeURIComponent(brand)}`),
  add: (body: RatingIn, key: string) => sandboxPost<RatingStored>(at, body, key),
  summary: (brand: string) => sandboxGet<RatingSummary>(`${at}/summary?brand_id=${encodeURIComponent(brand)}`),
};

export const SCALE = ["1, not at all", "2", "3", "4", "5, fully"] as const;
export const PROMISES: Record<RatingIn["promise"], string> = { kept: "Yes", partly: "Partly", broken: "No", none: "It promises nothing" };
export const formatName = (k: string) => pieceOf(k)?.t ?? words(k);

export interface Answers {
  given: Record<string, number>;
  promise: RatingIn["promise"] | "";
  publish: "" | "yes" | "no";
}

/** What is still open in the form; null when it can be sent. */
export function unanswered(questions: Record<string, string>, a: Answers): string | null {
  const open = Object.keys(questions).filter((q) => !a.given[q]).length + (a.promise ? 0 : 1) + (a.publish ? 0 : 1);
  return open ? `${open} ${open === 1 ? "answer is" : "answers are"} missing.` : null;
}
