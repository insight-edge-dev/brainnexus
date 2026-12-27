/**
 * What the parts of the installation are called on a page (Mission 45). A part that is not known here is "Another
 * service": its technical name stands in the folded technical details (``data-technical``), never in a sentence.
 */
const PARTS: [RegExp, string][] = [
  [/^automation-schedule:/, "An automation"],
  [/temporal.*(ui|web)/, "Page of the work queue"],
  [/temporal|queue/, "Work queue"],
  [/media/, "Media worker"],
  [/publish/, "Publishing worker"],
  [/worker|core/, "Worker"],
  [/backend|api/, "Application server"],
  [/frontend|web/, "Pages"],
  [/postgres|database|^db|^data$/, "Database"],
  [/minio|object|storage/, "File store"],
];

export const partName = (id: string): string => PARTS.find(([r]) => r.test(id))?.[1] ?? "Another service";
