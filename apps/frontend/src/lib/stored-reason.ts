/** The stored reason of a step, split into what a person reads and the technical text it came from (Mission 45). */

const LEAD = /^(HTTP \d{3}\s*(?:\(expected \([\d, ]*\)\)\s*)?)?(?:([A-Z][A-Z0-9]*_[A-Z0-9_]+)(?::\s*|$))?([\s\S]*)$/;

/** The same words as the server gives the people of a client (core/plain_reasons.py). */
const SAID: Record<string, string> = {
  TOPIC_ALREADY_PLANNED: "This topic is already in the brand's calendar, so nothing was made twice.",
  CATEGORY_NOT_ON_RECORD: "No category is set for this brand, so nobody knows which rules count.",
  CALENDAR_CONFLICT: "The time is taken, or the topic is already planned on this channel.",
  ILLEGAL_TRANSITION: "The plan of this piece was not approved when the work on it began.",
};

/** `technical` is null when the stored text is a plain sentence already. */
export function splitReason(text: string): { said: string; technical: string | null } {
  const [, http, code, rest] = LEAD.exec(text) ?? [];
  if (!http && !code) return { said: text, technical: null };
  const known = code ? SAID[code] : undefined;
  if (known) return { said: known, technical: text };
  // the rest of an answer of the server is written for programs; after a code alone stands a sentence
  if (http || !rest.trim()) return { said: "A step was refused, so the work stopped here.", technical: text };
  return { said: rest.charAt(0).toUpperCase() + rest.slice(1), technical: text };
}
