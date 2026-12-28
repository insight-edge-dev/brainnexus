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

/** The version of a part, with its technical ending in words. A part that was never released is still called a test version. */
export const versionText = (v: string): string => v.replace(/-sandbox$/, " (test version)");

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
