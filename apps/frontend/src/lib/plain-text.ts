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
