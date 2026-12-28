/**
 * Mission 40 recovery PA: pure helpers for the Intelligence Hub console (no React, no network), unit-tested in
 * e2e/m40r-intel-units.spec.ts. Types come from the generated client (src/contracts/generated.ts); the backend
 * remains the authority for every rule mirrored here (the console only explains a refusal before it is sent).
 */
import type { BriefOut, CollectionRun, SourceCreate } from "../contracts/generated";

export type SourceType = SourceCreate["source_type"];
export type PermissionBasis = NonNullable<SourceCreate["permission_basis"]>;

/** Source types the SYNTHETIC fixture collector serves (backend intelligence_collect.FAMILY). */
export const COLLECTED_TYPES: readonly SourceType[] = [
  "youtube_channel", "whatsapp_channel", "website", "rss_feed", "social_account", "news_aggregator", "newsletter",
  "podcast", "competitor_feed", "regulatory_filing", "industry_report", "web_page", "api_endpoint", "financial_data",
  "market_data", "custom",
];
/** Types whose address can be a feed (RSS, Atom) or a calendar file (backend feed_reader). */
export const FEED_TYPES: readonly SourceType[] = ["rss_feed", "competitor_feed", "regulatory_filing"];
/** Imported by a person only (backend MANUAL_SOURCE_TYPES). */
export const MANUAL_TYPES: readonly SourceType[] = ["manual_entry", "document"];
export const SOURCE_TYPES: readonly SourceType[] = [...COLLECTED_TYPES, ...MANUAL_TYPES];

export const PERMISSION_BASES: readonly { value: PermissionBasis; label: string; help: string }[] = [
  { value: "own_property", label: "Own property", help: "The client's own channel or site; also counts as the brand's own coverage." },
  { value: "public_api_terms", label: "Public API terms", help: "Public content collected within the platform's published API terms." },
  { value: "licensed", label: "Licensed", help: "A licence or data agreement covers collection and analysis." },
  { value: "client_supplied", label: "Client supplied", help: "The client exports and supplies the data (e.g. a WhatsApp channel export)." },
];

/** The backend's collection policy, mirrored for early feedback (SandboxError codes in brackets). */
export function sourcePolicyError(type: SourceType, basis: PermissionBasis | "" | null | undefined): string | null {
  if (MANUAL_TYPES.includes(type)) return null; // manual import: no permission basis needed
  if (!basis) return "A collected source needs a permission basis (PERMISSION_BASIS_REQUIRED).";
  if (type === "whatsapp_channel" && basis !== "own_property" && basis !== "client_supplied") {
    return "A WhatsApp channel is collected only from the client's own channel or a client-supplied export (PERMISSION_BASIS_INVALID).";
  }
  return null;
}

export interface ParsedRows {
  rows: SourceCreate[];
  errors: string[];
}

const BULK_MAX = 50;
const HEADER = /^\s*source_type\b/i;

/**
 * Bulk registration paste format, one source per line (tab, comma or semicolon separated):
 *   source_type, name, url (optional), permission_basis (optional for manual types)
 * A header line starting with "source_type" and blank lines are skipped. Every row is checked; any error rejects
 * the whole paste (the backend registers all rows or none).
 */
export function parseSourceRows(text: string): ParsedRows {
  const rows: SourceCreate[] = [];
  const errors: string[] = [];
  const seen = new Set<string>();
  const lines = text.split(/\r?\n/);
  lines.forEach((raw, i) => {
    const line = raw.trim();
    if (!line || (i === 0 && HEADER.test(line))) return;
    const n = i + 1;
    const cells = line.split(/\t|;|,(?=(?:[^"]*"[^"]*")*[^"]*$)/).map((c) => c.trim().replace(/^"(.*)"$/, "$1"));
    const [type = "", name = "", url = "", basis = ""] = cells;
    if (!SOURCE_TYPES.includes(type as SourceType)) {
      errors.push(`Line ${n}: unknown source type "${type}".`);
      return;
    }
    if (!name) {
      errors.push(`Line ${n}: a name is required.`);
      return;
    }
    if (name.length > 300) errors.push(`Line ${n}: the name is longer than 300 characters.`);
    if (url && !/^https?:\/\/\S+$/.test(url)) errors.push(`Line ${n}: the URL must start with http:// or https://.`);
    if (basis && !PERMISSION_BASES.some((b) => b.value === basis)) {
      errors.push(`Line ${n}: unknown permission basis "${basis}".`);
      return;
    }
    const policy = sourcePolicyError(type as SourceType, basis as PermissionBasis | "");
    if (policy) errors.push(`Line ${n}: ${policy}`);
    const key = `${type}|${name.toLowerCase()}`;
    if (seen.has(key)) errors.push(`Line ${n}: "${name}" appears twice in this paste.`);
    seen.add(key);
    const manual = MANUAL_TYPES.includes(type as SourceType);
    rows.push({
      source_type: type as SourceType,
      name,
      url: url || null,
      permission_basis: (basis || null) as PermissionBasis | null,
      collector: manual ? "manual" : "fixture",
    });
  });
  if (rows.length === 0 && errors.length === 0) errors.push("Paste at least one row.");
  if (rows.length > BULK_MAX) errors.push(`At most ${BULK_MAX} sources per paste (got ${rows.length}).`);
  return { rows, errors };
}

export type Tone = "ok" | "warn" | "bad" | "idle";

/** Freshness labels from the backend (intelligence_collect.freshness_label). */
export function freshnessTone(f: string | null | undefined): Tone {
  switch (f) {
    case "fresh":
      return "ok";
    case "aging":
      return "warn";
    case "stale":
    case "collector_disabled":
    case "revoked":
      return "bad";
    default:
      return "idle"; // never_collected, manual, unknown
  }
}

export function freshnessText(f: string | null | undefined): string {
  const t: Record<string, string> = {
    fresh: "Fresh",
    aging: "Aging",
    stale: "Stale",
    never_collected: "Never collected",
    manual: "Manual import",
    collector_disabled: "Collector disabled",
    revoked: "Revoked",
  };
  return f ? (t[f] ?? f) : "Not reported";
}

/** One line for a collection run; failures show their error code, never a zero count. */
export function runSummary(r: Pick<CollectionRun, "status" | "new_count" | "duplicate_count" | "rejected_count" | "quarantined_count" | "error_code">): string {
  if (r.status === "failed") return `Failed: ${r.error_code ?? "error not reported"}`;
  if (r.status === "running" || r.status === "pending") return "Running";
  return `${r.new_count} new · ${r.duplicate_count} duplicate · ${r.rejected_count} rejected · ${r.quarantined_count} quarantined`;
}

export function pct(score: number | null | undefined): string {
  return typeof score === "number" && Number.isFinite(score) ? `${Math.round(score * 100)}%` : "Not reported";
}

export interface BriefSection {
  key: string;
  title: string;
  status: "ok" | "no_data";
  content: unknown;
  evidence_item_ids: string[];
  note: string | null;
}

/** Brief sections as stored by the deterministic generator (older briefs may carry other shapes: skipped). */
export function briefSections(b: Pick<BriefOut, "sections">): BriefSection[] {
  return (b.sections ?? []).flatMap((s) => {
    const o = s as Record<string, unknown>;
    if (typeof o.key !== "string" || typeof o.title !== "string") return [];
    return [{
      key: o.key,
      title: o.title,
      status: o.status === "ok" ? "ok" : "no_data",
      content: o.content,
      evidence_item_ids: Array.isArray(o.evidence_item_ids) ? o.evidence_item_ids.filter((x): x is string => typeof x === "string") : [],
      note: typeof o.note === "string" ? o.note : null,
    } satisfies BriefSection];
  });
}

/** Records inside analysis payloads, read defensively: numbers stay numbers, anything else is "not reported". */
export function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function str(v: unknown): string | null {
  return typeof v === "string" && v ? v : null;
}

export function records(v: unknown): Record<string, unknown>[] {
  return Array.isArray(v) ? v.filter((x): x is Record<string, unknown> => !!x && typeof x === "object" && !Array.isArray(x)) : [];
}
