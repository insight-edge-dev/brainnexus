/**
 * Mission 45: journeys and conversions (/sandbox/v1/conversions). Journeys and callback sources are recorded and approved in
 * the registries (lib/registries-client.ts). The backend decides what counts; this file only asks and names.
 */
import type { ConversionAck, ConversionEventBody, ConversionEventRow, ConversionReport, JourneyChoices, ResultLearningView, ResultProposal, ResultProposeIn } from "../contracts/generated";
import { registerErrorText } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export const conversionsApi = {
  report: (brandId: string, start: string, end: string) => sandboxGet<ConversionReport>(`conversions?${new URLSearchParams({ brand_id: brandId, start, end })}`),
  choices: (brandId: string) => sandboxGet<JourneyChoices>(`conversions/choices?${new URLSearchParams({ brand_id: brandId })}`),
  record: (body: ConversionEventBody, key: string) => sandboxPost<ConversionAck>("conversions/events", body, key),
  suggestions: (brandId: string) => sandboxGet<ResultLearningView>(`conversions/learning?${new URLSearchParams({ brand_id: brandId })}`),
  suggest: (body: ResultProposeIn, key: string) => sandboxPost<ResultProposal>("conversions/learning", body, key),
};

export const HOW = {
  reported: { title: "Reported by the website", note: "Signed by the registered source, each counted once." },
  by_hand: { title: "Recorded by a person", note: "With the record it was read from. Never mixed with the reported ones." },
  practice: { title: "Practice, not real", note: "From pieces that only went to a stand-in." },
} as const;

/** The first and last day (UTC) of the last `days` days. */
export function period(days: number, now = new Date()): { start: string; end: string } {
  return { start: new Date(now.getTime() - (days - 1) * 86_400_000).toISOString().slice(0, 10), end: now.toISOString().slice(0, 10) };
}

/** Which earlier events of a visit, recorded by hand, can get the next step. */
export function openVisits(events: ConversionEventRow[], journey: string, kind: "qualified" | "conversion" | "reversal" | "opt_out"): ConversionEventRow[] {
  const own = events.filter((e) => e.journey === journey && e.recorded_via === "person");
  const before = kind === "reversal" ? "conversion" : "click";
  return own.filter((e) => e.kind === before && !own.some((x) => x.visit === e.visit && x.kind === kind));
}

/** A random code for one visit. It says nothing about a person. */
export function newVisit(): string {
  return `v${crypto.randomUUID().replace(/-/g, "").slice(0, 15)}`;
}

registerErrorText({
  PATH_NOT_ALLOWED: "The consent does not cover which pages a visit opens.",
  VISIT_OPTED_OUT: "This visit asked not to be measured. Nothing about it is stored any more.",
  DESTINATION_NOT_REGISTERED: "The page is not registered and approved for this brand.",
  LINK_NOT_IN_PIECE: "The published text does not link to this page.",
  PIECE_NOT_PUBLISHED: "A journey starts with a published piece.",
  PIECE_WITHDRAWN: "The approval of this piece was withdrawn.",
  CONSENT_MISSING: "The consent to measure is missing or was withdrawn.",
  SOURCE_NOT_REGISTERED: "The source is not registered and approved.",
  ACCOUNT_OF_ANOTHER_BRAND: "Another brand already uses this account of the provider.",
  SOURCE_OF_ANOTHER_PAGE: "The source reports about another page than this journey.",
  PIECE_NOT_FOUND: "This publication does not exist for this brand.",
  RECEIPT_EXPIRED: "The confirmation of this publication has run out.",
  JOURNEY_EXPIRED: "The journey has ended.",
  JOURNEY_NOT_REGISTERED: "No approved journey has this name.",
  DEFINITION_MISSING: "Nobody has recorded and approved what a qualified visit is.",
  DEFINITION_CHANGED: "The definition of a qualified visit has changed. Load the page again.",
  EVENT_CONFLICT: "This event was recorded before with other content.",
  ALREADY_COUNTED: "This visit already has this step. Nothing was counted twice.",
  MIXED_SOURCES: "The other steps of this visit came from the website.",
  EVENT_TIME: "The time must be after the publication and not in the future. Clicks and results are accepted up to 28 days later, taking a result back up to 180 days later.",
  NO_FINDING: "The figures do not name this piece now. Load the page again.",
  NOT_LEARNABLE: "The topic of this piece cannot be used as guidance.",
  ALREADY_ACTIVE: "Topics like this one already come first.",
  TOO_MUCH_GUIDANCE: "Many topics from results are in use. Take one version back in the Learning Center first.",
  PERSONAL_DATA: "Name the record, never a person: no e-mail address and no long number.",
});
