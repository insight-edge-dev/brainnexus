/** A stored record as words, and lists of name and value, for pages that would otherwise show its raw form (Mission 45). */
import { formatUtc, humanize } from "../../lib/format";
import { withoutCodes } from "../../lib/plain-text";

const TIME = /^\d{4}-\d\d-\d\dT\d\d:\d\d/;
const NONE = "nothing recorded";

export function plainValue(v: unknown): string | null {
  if (v === null || v === undefined || v === "") return NONE;
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return String(v);
  if (typeof v !== "string") return null;
  if (TIME.test(v)) return formatUtc(v);
  return /^[A-Z][A-Z0-9_]{3,}$/.test(v) ? humanize(v) : withoutCodes(v);
}

export function PlainRecord({ value }: { value: unknown }) {
  const text = plainValue(value);
  if (text !== null) return <>{text}</>;
  const rows: [string | null, unknown][] = Array.isArray(value) ? value.map((x) => [null, x]) : Object.entries(value as Record<string, unknown>);
  if (rows.length === 0) return <span className="muted">{NONE}</span>;
  return (
    <ul style={{ display: "grid", gap: "0.3rem", margin: 0, paddingLeft: "1.1rem", overflowWrap: "anywhere" }}>
      {rows.map(([k, v], i) => (
        <li key={k ?? i}>
          {k === null ? null : <strong>{humanize(k)}: </strong>}
          <PlainRecord value={v} />
        </li>
      ))}
    </ul>
  );
}
