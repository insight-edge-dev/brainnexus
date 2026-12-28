/**
 * Texts of the server that a person reads (Mission 45): stored gates, notes and reasons name the parts of the system by
 * their numbers ("fact check (A16 C038)"). The numbers help nobody on a page, so they are left out of the sentence; the
 * stored record keeps them. Nothing else of the text is changed.
 */
const CODE = "(?:W\\d{2}|[AOT]\\d{2}|C\\d{3})";
const IN_BRACKETS = new RegExp(`\\s*\\(${CODE}(?:[\\s,/+&]+${CODE})*\\)`, "g");
const PATH = new RegExp(`\\b[AO]\\d{2}\\s*/\\s*(?:[AO]\\d{2}|C\\d{3})\\b`, "g");

export function withoutCodes(text: string): string {
  return text
    .replace(/^NOT_RUN\b:?\s*/, "Not checked: ")
    .replace(IN_BRACKETS, "")
    .replace(PATH, "one step")
    .replace(/\bworkflow W\d{2}\b/gi, (m) => (m[0] === "W" ? "The workflow" : "the workflow"))
    .replace(/\bW\d{2}\b/g, "the workflow")
    .replace(/\b[AO]\d{2}\s+(?=[A-Z])/g, "")
    .trim();
}

/** The record of a working step as a person reads it before a decision: the same lines, without the numbers of our parts and without
 * fingerprints. The words of a draft are never changed like this. */
export const RECORD_NOTE = "Numbers of our own parts and fingerprints are left out here. The stored record keeps them.";
export const recordText = (text: string): string => text.split("\n").map((line) => reasonText(line)).filter(Boolean).join("\n");

/** The version of a part, with its technical ending in words. A part that was never released is still called a test version. */
export const versionText = (v: string): string => v.replace(/-sandbox$/, " (test version)");

/** Texts of our own records name practice with technical words. The meaning stays, the names go. The source of an entry
 * ("synthetic:demo:3") is an address and is left as it is. */
export function practiceText(text: string): string {
  const words = (s: string) => s.toLowerCase().replace(/_/g, " ");
  return text
    .replace(/\bprovider_gateway:mock\b/g, "no real service")
    .replace(/\bsynthetic-hash-v\d+\b/g, "practice method, no AI service")
    .replace(/\bmock connectors?\b/gi, "practice source")
    .replace(/(?<!:)\bsandbox_([a-z_]+)\b/gi, (_, rest: string) => `test ${words(rest)}`)
    .replace(/\bsandbox\b/gi, (w) => (w === "SANDBOX" ? "TEST" : w[0] === "S" ? "Test" : "test"))
    .replace(/\bsynthetic\b(?!:)/gi, (w) => (w === "SYNTHETIC" ? "MADE UP" : w[0] === "S" ? "Made-up" : "made-up"));
}

/** How a connection is made, without our name for the stand-in. */
export const transportText = (t: string): string => (t === "mock" ? "simulated" : t);

/** A reason a check wrote down: fingerprints of files are left out, and names of rules in capitals become words. The record keeps both. */
export function reasonText(text: string): string {
  return withoutCodes(text)
    .replace(/\s*:?\s*\[?(?:['"]?[0-9a-f]{32,64}['"]?(?:,\s*)?)+(?:\.\.\.|…)?\]?/g, "")
    .replace(/^MANDATORY_OVERRIDE:?\s*/, "Held whatever the score: ")
    .replace(/\b[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+\b/g, (c) => c.toLowerCase().replace(/_/g, " "))
    .replace(/\b(AUTHORIZATION|RIGHTS|COMPLIANCE)\b/g, (c) => c.toLowerCase())
    .trim();
}
