/**
 * Mission 43 (operator-approved beyond RC4; sandbox, pre-T00): client for the knowledge operations and learning
 * monitoring endpoints. Quarantine review, source health, document import, insights, shadow comparison, canary and
 * drift alerts. Nothing here activates a learning version: activation stays with the Learning Center's human approval.
 */
import type {
  CanaryIn,
  CanaryList,
  CanaryOut,
  DriftAlertList,
  DriftAlertOut,
  DriftScanOut,
  KnowledgeDocumentIn,
  KnowledgeInsights,
  KnowledgeRunOut,
  QuarantineDecisionIn,
  QuarantineDecisionOut,
  QuarantineList,
  ShadowIn,
  ShadowList,
  ShadowOut,
  SourceHealthList,
} from "../contracts/generated";
import { ldKey, qs, seg } from "./category-intel";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type OpsLevel = "client" | "shared";

export function knowledgeOpsApi(level: OpsLevel, tenantKey: string) {
  const client = `clients/${seg(tenantKey)}`;
  const quarantine = level === "client" ? `${client}/knowledge-quarantine` : "platform/knowledge/quarantine";
  const sources = level === "client" ? `${client}/knowledge-sources` : "platform/knowledge/sources";
  return {
    quarantine: () => sandboxGet<QuarantineList>(quarantine),
    decide: (itemId: string, body: QuarantineDecisionIn) => sandboxPost<QuarantineDecisionOut>(`${quarantine}/${seg(itemId)}/decision`, body, ldKey("quarantine")),
    health: () => sandboxGet<SourceHealthList>(level === "client" ? `${client}/knowledge-source-health` : "platform/knowledge/source-health"),
    importDocument: (sourceId: string, body: KnowledgeDocumentIn, key: string) => sandboxPost<KnowledgeRunOut>(`${sources}/${seg(sourceId)}/documents`, body, key),
    retryRun: (sourceId: string, runId: string) => sandboxPost<KnowledgeRunOut>(`${sources}/${seg(sourceId)}/runs/${seg(runId)}/retry`, undefined, ldKey("retry")),
  };
}

export const insightsApi = (tenantId: string, brandId: string, windowDays: number) =>
  sandboxGet<KnowledgeInsights>(`category-knowledge/insights${qs({ tenant_id: tenantId, brand_id: brandId, window_days: windowDays })}`);

export interface BrandScope {
  tenant_id: string;
  brand_id: string;
}

export const learningMonitorApi = {
  shadows: (s: BrandScope) => sandboxGet<ShadowList>(`learning/shadow-runs${qs({ ...s })}`),
  shadow: (body: ShadowIn) => sandboxPost<ShadowOut>("learning/shadow-runs", body, ldKey("shadow")),
  canaries: (s: BrandScope) => sandboxGet<CanaryList>(`learning/canaries${qs({ ...s })}`),
  startCanary: (body: CanaryIn) => sandboxPost<CanaryOut>("learning/canaries", body, ldKey("canary")),
  stopCanary: (id: string, s: BrandScope, reason: string) => sandboxPost<CanaryOut>(`learning/canaries/${seg(id)}/stop`, { ...s, reason }, ldKey("canary-stop")),
  alerts: (s: BrandScope) => sandboxGet<DriftAlertList>(`learning/drift/alerts${qs({ ...s })}`),
  scan: (s: BrandScope, windowDays: number) => sandboxPost<DriftScanOut>("learning/drift/scan", { ...s, window_days: windowDays }, ldKey("drift-scan")),
  acknowledge: (id: string, s: BrandScope, note: string) => sandboxPost<DriftAlertOut>(`learning/drift/alerts/${seg(id)}/acknowledge`, { ...s, note }, ldKey("drift-ack")),
};

// ---- insight rows (the backend's dictionaries, read defensively: a missing number stays null, never zero) ---------
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);
const rows = (v: unknown): Record<string, unknown>[] => (Array.isArray(v) ? v.filter((x): x is Record<string, unknown> => !!x && typeof x === "object") : []);

export interface TrendRow {
  topic: string;
  label: string;
  direction: string | null;
  current: number | null;
  previous: number | null;
  confidence: number | null;
}
export function trendRows(i: Pick<KnowledgeInsights, "trends">): TrendRow[] {
  return rows(i.trends.topics).map((t) => ({
    topic: str(t.topic) ?? "",
    label: str(t.label) ?? str(t.topic) ?? "topic not reported",
    direction: str(t.direction),
    current: num(t.current_count),
    previous: num(t.previous_count),
    confidence: num(t.confidence),
  }));
}

export interface OpportunityRow {
  topic: string;
  label: string;
  score: number | null;
  rationale: string | null;
}
export function opportunityRows(i: Pick<KnowledgeInsights, "opportunities">): OpportunityRow[] {
  return rows(i.opportunities.opportunities).map((o) => ({
    topic: str(o.topic) ?? "",
    label: str(o.label) ?? str(o.topic) ?? "topic not reported",
    score: num(o.score),
    rationale: str(o.rationale),
  }));
}

export interface CompetitorRow {
  id: string;
  name: string;
  items: number | null;
  topics: string[];
}
export function competitorRows(i: Pick<KnowledgeInsights, "competitors">): CompetitorRow[] {
  return rows(i.competitors).map((c) => ({
    id: str(c.competitor_id) ?? "",
    name: str(c.name) ?? "name not reported",
    items: c.status === "no_data" ? null : num(c.item_count),
    topics: rows(c.top_topics).map((t) => str(t.label) ?? str(t.topic) ?? "").filter(Boolean),
  }));
}

export function insufficientHistory(i: Pick<KnowledgeInsights, "trends">): string | null {
  if (i.trends.status !== "INSUFFICIENT_HISTORY") return null;
  return `${num(i.trends.history_days) ?? "not reported"} of ${num(i.trends.required_history_days) ?? "not reported"} days of history: no direction is claimed yet.`;
}

export function scoreText(v: number | null | undefined): string {
  return typeof v === "number" && Number.isFinite(v) ? v.toFixed(2) : "not reported";
}

// ---- document import ----------------------------------------------------------------------------------------------
/** sandbox/knowledge_collectors.py IMPORT_TYPES and MAX_IMPORT_BYTES. */
export const IMPORT_EXTENSIONS = [".txt", ".md", ".html", ".htm", ".csv", ".json", ".docx"] as const;
export const MAX_IMPORT_BYTES = 2 * 1024 * 1024;

export function importFileError(name: string, size: number): string | null {
  const ext = name.includes(".") ? name.slice(name.lastIndexOf(".")).toLowerCase() : "";
  if (!(IMPORT_EXTENSIONS as readonly string[]).includes(ext)) {
    return ext === ".pdf" ? "PDF is not read here: export its text first." : `Choose one of ${IMPORT_EXTENSIONS.join(", ")}.`;
  }
  if (size <= 0) return "The file is empty.";
  if (size > MAX_IMPORT_BYTES) return "The file is larger than 2 MiB.";
  return null;
}

export function toBase64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}
