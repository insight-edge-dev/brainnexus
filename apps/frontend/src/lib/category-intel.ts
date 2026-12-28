/**
 * Mission 41 Lane D (operator-approved beyond RC4; sandbox, pre-T00): typed client and pure helpers for category
 * intelligence: the dynamic taxonomy (Industry → Category → Subcategory → Niche), client authorization, brand niche
 * selection, the three knowledge levels (shared approved / private client / brand memory), knowledge sources and
 * collection runs, the "why this topic" references and the Learning Center.
 *
 * Every call goes through the same-origin BFF (/api/sandbox/* → /sandbox/v1/*) with the wire check of
 * sandbox-client.ts; there is no mock fallback. Types are the generated contract types. The backend decides every
 * authorization, scope, approval and policy; the helpers below only explain a refusal before a request is sent and
 * are unit-tested in e2e/m41-ld-units.spec.ts.
 */
import type {
  BrandNiches,
  BrandNichesIn,
  ClientIntelItemIn,
  ClientIntelList,
  ClientTaxonomy,
  ComposeIn,
  ComposeOut,
  KnowledgeCollectIn,
  KnowledgeDecisionIn,
  KnowledgeDecisionOut,
  KnowledgeGrantIn,
  KnowledgeGrantList,
  KnowledgeGrantOut,
  KnowledgeItemCreated,
  KnowledgeReasonIn,
  KnowledgeReference,
  KnowledgeRunList,
  KnowledgeRunOut,
  KnowledgeScheduleOut,
  KnowledgeSourceChange,
  KnowledgeSourceIn,
  KnowledgeSourceList,
  KnowledgeSourceOut,
  KnowledgeSourceStatusIn,
  KnowledgeStatusOut,
  LearningBenchmark,
  LearningFromExecutionIn,
  LearningFromMemoryIn,
  LearningProposalIn,
  LearningProposalList,
  LearningProposalOut,
  LearningTransitionIn,
  PromotionConsentIn,
  PromotionCreated,
  PromotionIn,
  PromotionList,
  PromotionQueue,
  PromotionStatusOut,
  SharedKnowledgeIn,
  SharedKnowledgeList,
  TaxonomyAuthorizationCell,
  TaxonomyAuthorizationIn,
  TaxonomyAuthorizationOut,
  TaxonomyMatrix,
  TaxonomyNodeCreate,
  TaxonomyNodeDetail,
  TaxonomyNodeList,
  TaxonomyNodeMove,
  SearchTermGroup,
  SearchTermIn,
  SearchTermList,
  SemanticIndexIn,
  SemanticJobOut,
  SemanticStateOut,
  TaxonomyNodeOut,
  TaxonomyNodeUpdate,
  TaxonomyReasonIn,
  TaxonomyRevokeOut,
  TaxonomySeedResult,
  TaxonomyStatusChange,
  UrlCheckOut,
  WhyThisTopic,
} from "../contracts/generated";
import { SandboxApiError, sandboxGet, sandboxPatch, sandboxPost, sandboxPut } from "./sandbox-client";

export const LD_LABEL = "Category intelligence";

// ---- request helpers ----------------------------------------------------------------------------------------------
/** The BFF proxy accepts only these path segments (app/api/sandbox/[...path]/route.ts): refuse anything else early. */
const SEGMENT = /^[A-Za-z0-9_.-]{1,128}$/;

export function seg(id: string): string {
  if (!SEGMENT.test(id)) throw new SandboxApiError("Invalid identifier.", 400, "VALIDATION_FAILED", null, false);
  return id;
}

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : "";
}

/** One Idempotency-Key per user intent (a double click cannot repeat a change). */
export function ldKey(prefix: string): string {
  const r = typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return `ld-${prefix}-${r}`;
}

export type ScopeLevel = "brand" | "shared";
export type LearningAction = "evaluate" | "approve" | "activate" | "rollback" | "reject";

// ---- Super Admin (platform) ---------------------------------------------------------------------------------------
export const taxonomyAdminApi = {
  nodes: (includeRetired = true) => sandboxGet<TaxonomyNodeList>(`platform/taxonomy/nodes${qs({ include_retired: includeRetired })}`),
  node: (nodeId: string) => sandboxGet<TaxonomyNodeDetail>(`platform/taxonomy/nodes/${seg(nodeId)}`),
  create: (body: TaxonomyNodeCreate, key: string) => sandboxPost<TaxonomyNodeOut>("platform/taxonomy/nodes", body, key),
  update: (nodeId: string, body: TaxonomyNodeUpdate) => sandboxPatch<TaxonomyNodeOut>(`platform/taxonomy/nodes/${seg(nodeId)}`, body),
  move: (nodeId: string, body: TaxonomyNodeMove, key: string) => sandboxPost<TaxonomyNodeOut>(`platform/taxonomy/nodes/${seg(nodeId)}/move`, body, key),
  retire: (nodeId: string, body: TaxonomyStatusChange, key: string) => sandboxPost<TaxonomyNodeOut>(`platform/taxonomy/nodes/${seg(nodeId)}/retire`, body, key),
  restore: (nodeId: string, body: TaxonomyStatusChange, key: string) => sandboxPost<TaxonomyNodeOut>(`platform/taxonomy/nodes/${seg(nodeId)}/restore`, body, key),
  seed: (key: string) => sandboxPost<TaxonomySeedResult>("platform/taxonomy/seed", {}, key),
  matrix: () => sandboxGet<TaxonomyMatrix>("platform/taxonomy/authorizations"),
  authorize: (tenantId: string, body: TaxonomyAuthorizationIn, key: string) =>
    sandboxPost<TaxonomyAuthorizationOut>(`platform/clients/${seg(tenantId)}/taxonomy`, body, key),
  revoke: (tenantId: string, authorizationId: string, body: TaxonomyReasonIn, key: string) =>
    sandboxPost<TaxonomyRevokeOut>(`platform/clients/${seg(tenantId)}/taxonomy/${seg(authorizationId)}/revoke`, body, key),
};

export const sharedKnowledgeAdminApi = {
  items: (nodeId?: string) => sandboxGet<SharedKnowledgeList>(`platform/knowledge/shared${qs({ node_id: nodeId, limit: 200 })}`),
  add: (body: SharedKnowledgeIn, key: string) => sandboxPost<KnowledgeItemCreated>("platform/knowledge/shared", body, key),
  review: (itemId: string, body: KnowledgeDecisionIn, key: string) =>
    sandboxPost<KnowledgeDecisionOut>(`platform/knowledge/shared/${seg(itemId)}/review`, body, key),
  revoke: (itemId: string, body: KnowledgeReasonIn, key: string) =>
    sandboxPost<KnowledgeStatusOut>(`platform/knowledge/shared/${seg(itemId)}/revoke`, body, key),
  terms: () => sandboxGet<SearchTermList>("platform/search-terms"),
  setTerms: (group: string, body: SearchTermIn) => sandboxPut<SearchTermGroup>(`platform/search-terms/${seg(group)}`, body),
  promotionQueue: () => sandboxGet<PromotionQueue>("platform/knowledge/promotions"),
  reviewPromotion: (tenantId: string, promotionId: string, body: KnowledgeDecisionIn, key: string) =>
    sandboxPost<PromotionStatusOut>(`platform/clients/${seg(tenantId)}/promotions/${seg(promotionId)}/review`, body, key),
};

/** Knowledge sources: platform (shared level, operator tenant) or one client's sources. */
export function sourcesApi(target: { level: "shared" } | { level: "client"; tenantId: string }) {
  const base = target.level === "shared" ? "platform/knowledge/sources" : `clients/${seg(target.tenantId)}/knowledge-sources`;
  return {
    list: () => sandboxGet<KnowledgeSourceList>(base),
    get: (sourceId: string) => sandboxGet<KnowledgeSourceOut>(`${base}/${seg(sourceId)}`),
    create: (body: KnowledgeSourceIn, key: string) => sandboxPost<KnowledgeSourceOut>(base, body, key),
    setStatus: (sourceId: string, body: KnowledgeSourceStatusIn, key: string) =>
      sandboxPost<KnowledgeSourceOut>(`${base}/${seg(sourceId)}/status`, body, key),
    change: (sourceId: string, body: KnowledgeSourceChange) => sandboxPatch<KnowledgeSourceOut>(`${base}/${seg(sourceId)}`, body),
    collect: (sourceId: string, body: KnowledgeCollectIn, key: string) =>
      sandboxPost<KnowledgeRunOut>(`${base}/${seg(sourceId)}/collect`, body, key),
    runs: (sourceId: string) => sandboxGet<KnowledgeRunList>(`${base}/${seg(sourceId)}/runs`),
    schedule: (sourceId: string) => sandboxGet<KnowledgeScheduleOut>(`${base}/${seg(sourceId)}/schedule`),
  };
}

// ---- client side --------------------------------------------------------------------------------------------------
export const clientKnowledgeApi = {
  taxonomy: (tenantId: string) => sandboxGet<ClientTaxonomy>(`clients/${seg(tenantId)}/taxonomy`),
  niches: (tenantId: string, brandId: string) => sandboxGet<BrandNiches>(`clients/${seg(tenantId)}/brands/${seg(brandId)}/niches`),
  setNiches: (tenantId: string, brandId: string, body: BrandNichesIn) =>
    sandboxPut<BrandNiches>(`clients/${seg(tenantId)}/brands/${seg(brandId)}/niches`, body),
  grants: (tenantId: string, brandId: string) => sandboxGet<KnowledgeGrantList>(`clients/${seg(tenantId)}/brands/${seg(brandId)}/knowledge-grants`),
  grant: (tenantId: string, brandId: string, body: KnowledgeGrantIn, key: string) =>
    sandboxPost<KnowledgeGrantOut>(`clients/${seg(tenantId)}/brands/${seg(brandId)}/knowledge-grants`, body, key),
  revokeGrant: (tenantId: string, brandId: string, grantId: string, body: TaxonomyReasonIn, key: string) =>
    sandboxPost<KnowledgeStatusOut>(`clients/${seg(tenantId)}/brands/${seg(brandId)}/knowledge-grants/${seg(grantId)}/revoke`, body, key),
  items: (tenantId: string, brandId?: string) => sandboxGet<ClientIntelList>(`clients/${seg(tenantId)}/client-intelligence${qs({ brand_id: brandId, limit: 200 })}`),
  addItem: (tenantId: string, body: ClientIntelItemIn, key: string) =>
    sandboxPost<KnowledgeItemCreated>(`clients/${seg(tenantId)}/client-intelligence`, body, key),
  reviewItem: (tenantId: string, itemId: string, body: KnowledgeDecisionIn, key: string) =>
    sandboxPost<KnowledgeDecisionOut>(`clients/${seg(tenantId)}/client-intelligence/${seg(itemId)}/review`, body, key),
  revokeItem: (tenantId: string, itemId: string, body: KnowledgeReasonIn, key: string) =>
    sandboxPost<KnowledgeStatusOut>(`clients/${seg(tenantId)}/client-intelligence/${seg(itemId)}/revoke`, body, key),
  shared: (tenantId: string, nodeId?: string) => sandboxGet<SharedKnowledgeList>(`clients/${seg(tenantId)}/shared-knowledge${qs({ node_id: nodeId, limit: 200 })}`),
  promotions: (tenantId: string) => sandboxGet<PromotionList>(`clients/${seg(tenantId)}/promotions`),
  propose: (tenantId: string, body: PromotionIn, key: string) => sandboxPost<PromotionCreated>(`clients/${seg(tenantId)}/promotions`, body, key),
  consent: (tenantId: string, promotionId: string, body: PromotionConsentIn, key: string) =>
    sandboxPost<PromotionStatusOut>(`clients/${seg(tenantId)}/promotions/${seg(promotionId)}/consent`, body, key),
  withdraw: (tenantId: string, promotionId: string, key: string) =>
    sandboxPost<PromotionStatusOut>(`clients/${seg(tenantId)}/promotions/${seg(promotionId)}/withdraw`, {}, key),
  compose: (body: ComposeIn, key: string) => sandboxPost<ComposeOut>("category-knowledge/compose", body, key),
  searchState: (brandId: string | null, levels: readonly string[]) =>
    sandboxGet<SemanticStateOut>(`category-knowledge/search-state${qs({ brand_id: brandId })}${brandId ? "&" : "?"}${levels.map((l) => `levels=${seg(l)}`).join("&")}`),
  prepareMeaning: (body: SemanticIndexIn, key: string) => sandboxPost<SemanticJobOut>("category-knowledge/semantic-index", body, key),
  why: (executionId: string, brandId: string, tenantId?: string | null) =>
    sandboxGet<WhyThisTopic>(`category-knowledge/executions/${seg(executionId)}/why${qs({ brand_id: brandId, tenant_id: tenantId })}`),
  urlCheck: (url: string, key: string) => sandboxPost<UrlCheckOut>("category-knowledge/url-check", { url }, key),
};

export const learningApi = {
  benchmark: () => sandboxGet<LearningBenchmark>("learning/benchmark"),
  proposals: (scope: { scope_level: ScopeLevel; tenant_id?: string | null; brand_id?: string | null }) =>
    sandboxGet<LearningProposalList>(`learning/proposals${qs(scope)}`),
  create: (body: LearningProposalIn, key: string) => sandboxPost<LearningProposalOut>("learning/proposals", body, key),
  fromMemory: (body: LearningFromMemoryIn, key: string) => sandboxPost<LearningProposalOut>("learning/proposals/from-memory", body, key),
  /** Mission 41 Lane G (finding 7): seed from an independently approved W16 / W18 result of this brand. */
  fromExecution: (body: LearningFromExecutionIn, key: string) => sandboxPost<LearningProposalOut>("learning/proposals/from-execution", body, key),
  transition: (proposalId: string, action: LearningAction, body: LearningTransitionIn, key: string) =>
    sandboxPost<LearningProposalOut>(`learning/proposals/${seg(proposalId)}/${action}`, body, key),
};

// ---- taxonomy helpers ---------------------------------------------------------------------------------------------
export const TAXONOMY_LEVELS = ["industry", "category", "subcategory", "niche"] as const;
export type TaxonomyLevel = (typeof TAXONOMY_LEVELS)[number];
/** core/taxonomy.py PARENT_LEVEL: each level sits exactly one level below its parent (LEVEL_MISMATCH otherwise). */
export const PARENT_LEVEL: Record<TaxonomyLevel, TaxonomyLevel | null> = { industry: null, category: "industry", subcategory: "category", niche: "subcategory" };
export const SLUG_RE = /^[a-z0-9][a-z0-9-]{0,62}$/;
export const UUID_RE = /^[0-9a-fA-F-]{36}$/;
export const MAX_KEYWORDS = 40;

export function isLevel(v: string): v is TaxonomyLevel {
  return (TAXONOMY_LEVELS as readonly string[]).includes(v);
}

export function childLevel(level: string): TaxonomyLevel | null {
  const i = (TAXONOMY_LEVELS as readonly string[]).indexOf(level);
  return i >= 0 && i < TAXONOMY_LEVELS.length - 1 ? TAXONOMY_LEVELS[i + 1] : null;
}

/** A slug proposal from a name (the person can still edit it; the backend re-checks the pattern). */
export function slugify(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 63)
    .replace(/-+$/g, "");
}

/** core/taxonomy.py clean_keywords: whitespace collapsed, lower-cased, de-duplicated, 1-60 characters, at most 40. */
export function parseKeywords(text: string): { keywords: string[]; errors: string[] } {
  const keywords: string[] = [];
  const errors: string[] = [];
  for (const raw of text.split(/[,;\n]/)) {
    const k = raw.replace(/\s+/g, " ").trim().toLowerCase();
    if (!k) continue;
    if (k.length > 60) {
      errors.push(`Keyword "${k.slice(0, 20)}…" is longer than 60 characters.`);
      continue;
    }
    if (!keywords.includes(k)) keywords.push(k);
  }
  if (keywords.length > MAX_KEYWORDS) errors.push(`At most ${MAX_KEYWORDS} keywords per node (got ${keywords.length}).`);
  return { keywords, errors };
}

export interface NodeForm {
  level: string;
  parent_id: string | null;
  slug: string;
  name: string;
  description: string;
}

/** Mirrors the create rules (TaxonomyNodeCreate + core/taxonomy.py) for early feedback. */
export function nodeFormErrors(f: NodeForm, parent: Pick<TaxonomyNodeOut, "level" | "effective_status"> | null): string[] {
  const e: string[] = [];
  if (!isLevel(f.level)) e.push("Level: choose industry, category, subcategory or niche.");
  const want = isLevel(f.level) ? PARENT_LEVEL[f.level] : null;
  if (isLevel(f.level) && want === null && f.parent_id) e.push("An industry has no parent.");
  if (want !== null) {
    if (!f.parent_id) e.push(`A ${f.level} needs a parent ${want}.`);
    else if (parent && parent.level !== want) e.push(`A ${f.level} must sit under a ${want} (LEVEL_MISMATCH).`);
    else if (parent && parent.effective_status !== "active") e.push("The entry above it is retired.");
  }
  if (!SLUG_RE.test(f.slug)) e.push("Slug: lowercase letters, digits and hyphens, starting with a letter or digit (max 63).");
  const n = f.name.trim().length;
  if (n < 1 || n > 120) e.push("Name: 1–120 characters.");
  if (f.description.length > 2000) e.push("Description: at most 2000 characters.");
  return e;
}

export interface TreeNode {
  node: TaxonomyNodeOut;
  depth: number;
  children: TreeNode[];
}

const byName = (a: TaxonomyNodeOut, b: TaxonomyNodeOut) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()) || a.node_id.localeCompare(b.node_id);

/** Nodes as a forest: roots are nodes without a (known) parent; siblings are sorted by name. Nodes caught in a parent
 * cycle (never produced by the backend) are still shown: each unreached node starts its own root, so nothing vanishes. */
export function buildTree(nodes: readonly TaxonomyNodeOut[]): TreeNode[] {
  const ids = new Set(nodes.map((n) => n.node_id));
  const kids = new Map<string, TaxonomyNodeOut[]>();
  const roots: TaxonomyNodeOut[] = [];
  for (const n of nodes) {
    if (n.parent_id && ids.has(n.parent_id) && n.parent_id !== n.node_id) {
      const l = kids.get(n.parent_id) ?? [];
      l.push(n);
      kids.set(n.parent_id, l);
    } else roots.push(n);
  }
  const seen = new Set<string>();
  const make = (n: TaxonomyNodeOut, depth: number): TreeNode => {
    seen.add(n.node_id);
    const children = (kids.get(n.node_id) ?? []).filter((c) => !seen.has(c.node_id)).sort(byName).map((c) => make(c, depth + 1));
    return { node: n, depth, children };
  };
  const out = roots.sort(byName).map((r) => make(r, 0));
  for (const n of [...nodes].sort(byName)) if (!seen.has(n.node_id)) out.push(make(n, 0));
  return out;
}

export interface FlatRow {
  node: TaxonomyNodeOut;
  depth: number;
  childCount: number;
}

/** Depth-first rows; a collapsed node hides its subtree. */
export function flattenTree(tree: readonly TreeNode[], collapsed: ReadonlySet<string> = new Set()): FlatRow[] {
  const out: FlatRow[] = [];
  const walk = (t: TreeNode) => {
    out.push({ node: t.node, depth: t.depth, childCount: t.children.length });
    if (!collapsed.has(t.node.node_id)) t.children.forEach(walk);
  };
  tree.forEach(walk);
  return out;
}

/** Matching nodes plus every ancestor (so a match is shown in its place in the tree). */
export function filterNodes(nodes: readonly TaxonomyNodeOut[], query: string, includeRetired = true): TaxonomyNodeOut[] {
  const q = query.trim().toLowerCase();
  const visible = nodes.filter((n) => includeRetired || n.effective_status === "active");
  if (!q) return visible;
  const byId = new Map(visible.map((n) => [n.node_id, n]));
  const keep = new Set<string>();
  for (const n of visible) {
    const hay = [n.name, n.slug, n.path_label, ...(n.keywords ?? [])].join(" ").toLowerCase();
    if (!hay.includes(q)) continue;
    let cur: TaxonomyNodeOut | undefined = n;
    while (cur && !keep.has(cur.node_id)) {
      keep.add(cur.node_id);
      cur = cur.parent_id ? byId.get(cur.parent_id) : undefined;
    }
  }
  return visible.filter((n) => keep.has(n.node_id));
}

/** Where a node can move: active nodes of its parent level, not its current parent (NO_CHANGE) and never an industry move. */
export function moveTargets(nodes: readonly TaxonomyNodeOut[], node: TaxonomyNodeOut): TaxonomyNodeOut[] {
  const want = isLevel(node.level) ? PARENT_LEVEL[node.level] : null;
  if (!want) return [];
  return nodes.filter((n) => n.level === want && n.effective_status === "active" && n.node_id !== node.parent_id).sort(byName);
}

export function levelCounts(counts: Record<string, number> | null | undefined): { level: TaxonomyLevel; count: number | null }[] {
  return TAXONOMY_LEVELS.map((level) => ({ level, count: counts && typeof counts[level] === "number" ? counts[level] : null }));
}

// ---- client authorization matrix ----------------------------------------------------------------------------------
export type CellState = "direct" | "inherited" | "partial" | "none";

export function ancestorsOf(nodeId: string, byId: ReadonlyMap<string, Pick<TaxonomyNodeOut, "node_id" | "parent_id">>): string[] {
  const out: string[] = [];
  const seen = new Set<string>([nodeId]);
  let cur = byId.get(nodeId)?.parent_id ?? null;
  while (cur && !seen.has(cur)) {
    out.push(cur);
    seen.add(cur);
    cur = byId.get(cur)?.parent_id ?? null;
  }
  return out;
}

/**
 * One matrix cell (a client × a column node): "direct" when the node itself is authorized, "inherited" when an
 * ancestor is (its whole subtree is authorized), "partial" when only nodes below it are, else "none". The backend's
 * authorized set is the union of the authorized subtrees; this view only explains it.
 */
export function matrixCell(
  columnId: string,
  auths: readonly Pick<TaxonomyAuthorizationCell, "node_id" | "authorization_id">[],
  byId: ReadonlyMap<string, Pick<TaxonomyNodeOut, "node_id" | "parent_id">>,
): { state: CellState; direct: string | null; below: number } {
  const authorized = new Map(auths.map((a) => [a.node_id, a.authorization_id]));
  if (authorized.has(columnId)) return { state: "direct", direct: authorized.get(columnId) ?? null, below: 0 };
  if (ancestorsOf(columnId, byId).some((a) => authorized.has(a))) return { state: "inherited", direct: null, below: 0 };
  const below = auths.filter((a) => ancestorsOf(a.node_id, byId).includes(columnId)).length;
  return { state: below > 0 ? "partial" : "none", direct: null, below };
}

export const CELL_TEXT: Record<CellState, string> = {
  direct: "Authorized",
  inherited: "Inherited",
  partial: "Part",
  none: "—",
};

// ---- brand niches -------------------------------------------------------------------------------------------------
export interface NicheDraft {
  node_ids: string[];
  primary_node_id: string | null;
}

/** Toggle one node; removing the primary moves "primary" to the first remaining selection (or none). */
export function toggleNiche(d: NicheDraft, nodeId: string): NicheDraft {
  if (d.node_ids.includes(nodeId)) {
    const node_ids = d.node_ids.filter((n) => n !== nodeId);
    return { node_ids, primary_node_id: d.primary_node_id === nodeId ? (node_ids[0] ?? null) : d.primary_node_id };
  }
  const node_ids = [...d.node_ids, nodeId];
  return { node_ids, primary_node_id: d.primary_node_id ?? nodeId };
}

/** core/taxonomy.py set_brand_niches rules: unique, at most max, primary among them, every node authorized. */
export function nicheErrors(d: NicheDraft, max: number, authorized: ReadonlySet<string>): string[] {
  const e: string[] = [];
  if (new Set(d.node_ids).size !== d.node_ids.length) e.push("Each niche can be selected once.");
  if (d.node_ids.length > max) e.push(`At most ${max} niches per brand (selected ${d.node_ids.length}).`);
  if (d.primary_node_id && !d.node_ids.includes(d.primary_node_id)) e.push("The primary niche must be one of the selected niches.");
  const outside = d.node_ids.filter((n) => !authorized.has(n));
  if (outside.length) e.push(`${outside.length} selected node(s) are outside the client's authorized taxonomy (NICHE_NOT_AUTHORIZED).`);
  return e;
}

export function sameDraft(a: NicheDraft, b: NicheDraft): boolean {
  return a.primary_node_id === b.primary_node_id && a.node_ids.length === b.node_ids.length && a.node_ids.every((n) => b.node_ids.includes(n));
}

// ---- knowledge levels ---------------------------------------------------------------------------------------------
export type KnowledgeLevel = "shared" | "client" | "brand";
export const KNOWLEDGE_LEVELS: readonly KnowledgeLevel[] = ["shared", "client", "brand"];

export const LEVEL_TEXT: Record<KnowledgeLevel, { title: string; rule: string }> = {
  shared: {
    title: "Shared industry knowledge",
    rule: "Approved by an independent platform reviewer, from a curated platform source or a consented client promotion. Visible to every client authorized for the node; never another client's private data.",
  },
  client: {
    title: "Private client intelligence",
    rule: "Owned by this client. Reaches a brand only through an explicit per-brand grant, and only after an independent human review.",
  },
  brand: {
    title: "Brand memory",
    rule: "The brand's own knowledge and memory (per brand, never shared across brands).",
  },
};

export function levelTitle(level: string | null | undefined): string {
  return level && level in LEVEL_TEXT ? LEVEL_TEXT[level as KnowledgeLevel].title : level ? level : "not reported";
}

/** Composer candidate counts: a level that was not requested is null; a missing key is "not reported" (never 0). */
export function candidateText(candidates: Record<string, number | null> | null | undefined, level: string): string {
  if (!candidates || !(level in candidates)) return "not reported";
  const v = candidates[level];
  if (v === null) return "not requested";
  return typeof v === "number" && Number.isFinite(v) ? String(v) : "not reported";
}

export type Tone = "ok" | "warn" | "bad" | "idle";

/** Knowledge freshness (memory/category_knowledge.py freshness): fresh ≤30 days, aging ≤90, stale beyond. */
export function knowledgeFreshnessTone(f: string | null | undefined): Tone {
  return f === "fresh" ? "ok" : f === "aging" ? "warn" : f === "stale" ? "bad" : "idle";
}

export function knowledgeFreshnessText(f: string | null | undefined): string {
  const t: Record<string, string> = { fresh: "Fresh (≤30 days)", aging: "Aging (≤90 days)", stale: "Stale (>90 days)", unknown: "Undated" };
  return f ? (t[f] ?? f) : "not reported";
}

/** Review states (unreviewed / approved / rejected) and promotion statuses (proposed / consented / approved / rejected / withdrawn). */
export function reviewTone(s: string | null | undefined): Tone {
  if (s === "approved" || s === "active") return "ok";
  if (s === "unreviewed" || s === "proposed" || s === "consented") return "warn";
  if (s === "rejected" || s === "revoked" || s === "withdrawn" || s === "quarantined") return "bad";
  return "idle";
}

/** Usage of a composed item or a recorded reference. */
export function usageText(u: string | null | undefined): string {
  const t: Record<string, string> = {
    claim_support: "May support a claim (independently approved)",
    context_only: "Context only (not approved for claims)",
    context: "Assembled as context",
    provided: "Provided to a step",
    cited: "Cited by a step",
  };
  return u ? (t[u] ?? u) : "not reported";
}

/** Recorded references grouped by level (shared, client, brand), each group in the backend's order. */
export function groupReferences(refs: readonly KnowledgeReference[]): { level: KnowledgeLevel; refs: KnowledgeReference[] }[] {
  return KNOWLEDGE_LEVELS.map((level) => ({ level, refs: refs.filter((r) => r.level === level) })).filter((g) => g.refs.length > 0);
}

export interface UsedKnowledge extends KnowledgeReference {
  /** What it was used for, each once, and in how many steps. */
  purposes: string[];
  steps: number;
}

/** One line for each entry and kind of use: several steps of one piece use the same entry again. */
export function joinUses(refs: readonly KnowledgeReference[]): UsedKnowledge[] {
  const out = new Map<string, UsedKnowledge>();
  const steps = new Map<string, Set<string>>();
  for (const r of refs) {
    const key = `${r.item_ref}|${r.usage}|${r.claim_support}`;
    const x = out.get(key) ?? { ...r, purposes: [], steps: 0 };
    const seen = (steps.get(key) ?? new Set<string>()).add(r.step_id);
    if (!x.purposes.includes(r.purpose)) x.purposes.push(r.purpose);
    x.steps = seen.size;
    steps.set(key, seen);
    out.set(key, x);
  }
  return [...out.values()];
}

/** A reference's display title: the backend withholds shared titles (another client may be the origin) and brand titles for client viewers. */
export function referenceTitle(r: Pick<KnowledgeReference, "title" | "level" | "node_path" | "source_label" | "item_ref">): string {
  if (r.title) return r.title;
  if (r.level === "shared") return `Shared item · ${r.node_path ?? r.source_label ?? "node not reported"}`;
  if (r.level === "brand") return `Brand memory item · ${r.source_label ?? "source not reported"}`;
  return r.source_label ?? r.item_ref;
}

/** A promotion's identifier removal summary ({kind, count} rows; the removed values are never returned). */
export function strippedText(stripped: readonly Record<string, unknown>[] | null | undefined): string {
  if (!Array.isArray(stripped)) return "identifier removal not reported";
  const parts = stripped.flatMap((s) => (s && typeof s.kind === "string" && typeof s.count === "number" ? [`${s.count} ${s.kind.replace(/_/g, " ")}`] : []));
  return parts.length ? `removed: ${parts.join(", ")}` : "no identifier found to remove";
}

export function countOf(counts: Record<string, number> | null | undefined, key: string): number | null {
  return counts && typeof counts[key] === "number" && Number.isFinite(counts[key]) ? counts[key] : null;
}

// ---- knowledge sources --------------------------------------------------------------------------------------------
export const COLLECTORS = [
  { value: "fixture", label: "Test data", real: false },
  { value: "manual", label: "Manual entry", real: false },
  { value: "rss", label: "RSS feed (real collector: disabled)", real: true },
  { value: "website_fetch", label: "Website fetch (real collector: disabled)", real: true },
  { value: "public_api", label: "Public API (real collector: disabled)", real: true },
  { value: "youtube_channel", label: "YouTube channel feed (real collector: disabled)", real: true },
  { value: "document_upload", label: "Uploaded documents", real: false },
  { value: "licensed_import", label: "Licensed data import", real: false },
  { value: "social_export", label: "Authorized social export", real: false },
  { value: "client_knowledge", label: "Client knowledge", real: false },
] as const;
export type Collector = (typeof COLLECTORS)[number]["value"];
export const REAL_COLLECTORS: readonly string[] = COLLECTORS.filter((c) => c.real).map((c) => c.value);
/** Mission 43: a person supplies the entries or a file (sandbox/knowledge_collectors.py IMPORT_COLLECTORS). */
export const IMPORT_COLLECTORS: readonly string[] = ["document_upload", "licensed_import", "social_export", "client_knowledge"];
export const KNOWLEDGE_PERMISSION_BASES = [
  { value: "own_property", label: "Own property" },
  { value: "public_api_terms", label: "Public API terms" },
  { value: "licensed", label: "Licensed" },
  { value: "client_supplied", label: "Client supplied" },
  { value: "open_license", label: "Open licence" },
] as const;
export type KnowledgePermissionBasis = (typeof KNOWLEDGE_PERMISSION_BASES)[number]["value"];

export interface SourceForm {
  level: "shared" | "client";
  node_id: string;
  name: string;
  collector: Collector;
  url: string;
  permission_basis: KnowledgePermissionBasis | "";
  terms_url: string;
  terms_reviewed: boolean;
  robots_policy: "allowed" | "disallowed" | "not_applicable" | "unknown";
  /** Licence or authorization reference (required by the licensed and social imports). */
  compliance_notes?: string;
  /** Set only for a source that covers a competitor's public content. */
  competitor_label?: string;
}

/** sandbox/knowledge_acquisition.py create_source rules, mirrored for early feedback (codes in brackets). */
export function sourceFormErrors(f: SourceForm): string[] {
  const e: string[] = [];
  if (!UUID_RE.test(f.node_id)) e.push("Choose the taxonomy node this source covers.");
  const n = f.name.trim().length;
  if (n < 1 || n > 200) e.push("Name: 1–200 characters.");
  if (!f.permission_basis) e.push("A permission basis is required (PERMISSION_BASIS_REQUIRED).");
  if (f.level === "shared" && f.permission_basis === "client_supplied") e.push("A platform source cannot rest on client-supplied rights.");
  if (f.robots_policy === "disallowed") e.push("The website does not allow reading by programs.");
  for (const [label, v] of [["URL", f.url], ["Terms URL", f.terms_url]] as const) {
    if (v && !/^https?:\/\/\S+$/i.test(v)) e.push(`${label}: must start with http:// or https://.`);
  }
  if (f.collector === "client_knowledge" && f.level !== "client") e.push("Client knowledge is never a platform source.");
  if (f.collector === "licensed_import" && (f.permission_basis !== "licensed" || !f.terms_reviewed || !f.compliance_notes?.trim())) {
    e.push("A licensed import needs the Licensed basis, reviewed terms and the licence reference (COMPLIANCE_REQUIRED).");
  }
  if (f.collector === "social_export" && ((f.permission_basis !== "own_property" && f.permission_basis !== "client_supplied") || !f.compliance_notes?.trim())) {
    e.push("A social export needs the account owner's authorization: Own property or Client supplied, and its reference (COMPLIANCE_REQUIRED).");
  }
  if (REAL_COLLECTORS.includes(f.collector)) {
    if (!f.url || !f.terms_url || !f.terms_reviewed) e.push("A real collector needs a URL, a terms URL and reviewed terms (COMPLIANCE_REQUIRED).");
    if (f.robots_policy !== "allowed" && f.robots_policy !== "not_applicable") e.push("A real collector needs robots allowed or not applicable (COMPLIANCE_REQUIRED).");
  }
  return e;
}

/** One line for a knowledge collection run; a failure shows its code, never a zero count. */
export function knowledgeRunSummary(r: Pick<KnowledgeRunOut, "status" | "new_count" | "duplicate_count" | "rejected_count" | "quarantined_count" | "error_code">): string {
  if (r.status === "failed") return `Failed: ${r.error_code ?? "error not reported"}`;
  if (r.status === "running") return "Running";
  return `${r.new_count} new · ${r.duplicate_count} duplicate · ${r.rejected_count} rejected · ${r.quarantined_count} quarantined`;
}

export interface ParsedEntries {
  entries: { title: string; content: string }[];
  errors: string[];
}

/** Manual entries, one per block separated by a blank line: the first line is the title, the rest the content. */
export function parseEntries(text: string): ParsedEntries {
  const entries: { title: string; content: string }[] = [];
  const errors: string[] = [];
  const blocks = text.split(/\r?\n\s*\r?\n/).map((b) => b.trim()).filter(Boolean);
  blocks.forEach((b, i) => {
    const [first, ...rest] = b.split(/\r?\n/);
    const title = first.trim();
    const content = rest.join("\n").trim();
    if (!title || title.length > 300) errors.push(`Entry ${i + 1}: the title (first line) must be 1–300 characters.`);
    if (!content) errors.push(`Entry ${i + 1}: add the content below the title line.`);
    else if (content.length > 20000) errors.push(`Entry ${i + 1}: the content is longer than 20000 characters.`);
    entries.push({ title, content });
  });
  if (entries.length === 0) errors.push("Paste at least one entry (title line, then content).");
  if (entries.length > 200) errors.push(`At most 200 entries per run (got ${entries.length}).`);
  return { entries, errors };
}

// ---- Learning Center ----------------------------------------------------------------------------------------------
export const WEIGHT_KEYS = ["relevance", "freshness", "level_brand", "level_client", "level_shared"] as const;
export type WeightKey = (typeof WEIGHT_KEYS)[number];
export const WEIGHT_TEXT: Record<WeightKey, string> = {
  relevance: "Fits the question",
  freshness: "How new it is",
  level_brand: "Extra for knowledge of the brand",
  level_client: "Extra for knowledge of the client",
  level_shared: "Extra for shared knowledge",
};
export const TEMPLATE_FIELDS = ["topic", "audience", "platform", "niche"] as const;
export const TARGET_RE = /^[a-z][a-z0-9_.:-]{1,99}$/;
export const TOPIC_KEY_RE = /^[a-z][a-z0-9]*(_[a-z0-9]+)*$/;

/** memory/category_knowledge.py check_weights: every key, each 0..1, relevance > 0. */
export function weightErrors(w: Partial<Record<WeightKey, number | null>>): string[] {
  const e: string[] = [];
  for (const k of WEIGHT_KEYS) {
    const v = w[k];
    if (typeof v !== "number" || !Number.isFinite(v)) e.push(`${WEIGHT_TEXT[k]}: a number between 0 and 1 is required.`);
    else if (v < 0 || v > 1) e.push(`${WEIGHT_TEXT[k]}: must be between 0 and 1.`);
  }
  if (typeof w.relevance === "number" && w.relevance <= 0) e.push("\"Fits the question\" must be greater than 0.");
  return e;
}

/** Template text checks: hard limits (the backend refuses) vs evaluation warnings (the synthetic evaluation fails). */
export function templateCheck(t: string): { errors: string[]; warnings: string[]; placeholders: string[] } {
  const errors: string[] = [];
  const warnings: string[] = [];
  if (t.length < 20 || t.length > 4000) errors.push("Template: 20–4000 characters.");
  const placeholders = [...new Set([...t.matchAll(/\{([^{}]*)\}/g)].map((m) => m[1].trim()))].filter(Boolean).sort();
  if (!placeholders.includes("topic")) warnings.push("The template has no {topic} placeholder: the evaluation will fail.");
  const unknown = placeholders.filter((p) => !(TEMPLATE_FIELDS as readonly string[]).includes(p));
  if (unknown.length) warnings.push(`Unknown placeholder(s) ${unknown.map((u) => `{${u}}`).join(", ")}: the evaluation will fail.`);
  return { errors, warnings, placeholders };
}

/** "topic_key: 0.4" lines (":" or "="). Keys must be snake_case (the backend refuses others); shares should sum to 1. */
export function parseTopicMix(text: string): { mix: Record<string, number>; errors: string[]; warnings: string[] } {
  const mix: Record<string, number> = {};
  const errors: string[] = [];
  const warnings: string[] = [];
  text.split(/\r?\n/).forEach((raw, i) => {
    const line = raw.trim();
    if (!line) return;
    const m = /^([^:=]+)[:=]\s*(.+)$/.exec(line);
    if (!m) {
      errors.push(`Line ${i + 1}: write topic_key: share.`);
      return;
    }
    const key = m[1].trim();
    const share = Number(m[2].trim());
    if (!TOPIC_KEY_RE.test(key) || key.length > 40) errors.push(`Line ${i + 1}: "${key}" may only have small letters, numbers and single underscores, for example starter_care (at most 40).`);
    else if (key in mix) errors.push(`Line ${i + 1}: "${key}" appears twice.`);
    if (!Number.isFinite(share)) errors.push(`Line ${i + 1}: the share must be a number.`);
    else mix[key] = share;
  });
  const n = Object.keys(mix).length;
  if (n < 1 || n > 12) errors.push("The topic mix needs 1–12 topics.");
  const vals = Object.values(mix);
  if (vals.some((v) => v < 0 || v > 1)) warnings.push("Every share should be between 0 and 1: the evaluation will fail.");
  else if (n && Math.abs(vals.reduce((a, b) => a + b, 0) - 1) > 1e-3) warnings.push("The shares do not sum to 1: the evaluation will fail.");
  return { mix, errors, warnings };
}

/**
 * Mission 41 Lane G (finding 7): the "seed from an approved analytics report" form. Mirrors LearningFromExecutionIn
 * (sandbox/category_router.py) for early feedback; the backend decides whether the execution is this brand's, is a
 * W16 / W18 result with usable evidence and carries an independent GO.
 */
export function fromExecutionForm(f: { executionId: string; mix: string; cadence: string; note: string }): {
  errors: string[];
  warnings: string[];
  body: Omit<LearningFromExecutionIn, "tenant_id" | "brand_id"> | null;
} {
  const errors: string[] = [];
  const executionId = f.executionId.trim();
  if (!UUID_RE.test(executionId)) errors.push("The number of a performance report or an improvement proposal of this brand.");
  const tm = parseTopicMix(f.mix);
  errors.push(...tm.errors);
  const cad = f.cadence.trim();
  if (cad && !/^\d+$/.test(cad)) errors.push("Cadence: a whole number of posts per week (1–21).");
  else if (cad && (Number(cad) < 1 || Number(cad) > 21)) errors.push("Cadence: 1–21 per week.");
  const note = f.note.trim();
  if (note && (note.length < 3 || note.length > 500)) errors.push("Note: 3–500 characters, or leave it empty.");
  const body = errors.length
    ? null
    : { execution_id: executionId, topic_mix: tm.mix, cadence_per_week: cad ? Number(cad) : null, ...(note ? { note } : {}) };
  return { errors, warnings: tm.warnings, body };
}

/** The server-built citation of a proposal seeded from an execution (payload.source); null for any other proposal. */
export function seedSourceText(payload: Record<string, unknown> | null | undefined): string | null {
  const src = payload?.source;
  if (!src || typeof src !== "object" || Array.isArray(src)) return null;
  const s = src as Record<string, unknown>;
  // Mission 45: what people said about pieces, and a planned comparison of published pieces
  if (s.kind === "feedback") {
    const [n, m] = [Number(s.pieces) || 0, Number(s.people) || 0];
    return `rests on what ${m} ${m === 1 ? "person" : "people"} said about ${n} ${n === 1 ? "piece" : "pieces"}${s.evidence_synthetic_only === true ? " (practice)" : ""}`;
  }
  if (s.kind === "experiment") return `rests on a comparison of ${Number(s.pieces) || 0} published pieces, ${String(s.window_days)} days each`;
  if (typeof s.execution_id !== "string" || typeof s.workflow !== "string") return null;
  const approval = s.approval && typeof s.approval === "object" ? (s.approval as Record<string, unknown>) : {};
  const refs = typeof s.knowledge_references_total === "number" ? `${s.knowledge_references_total} knowledge reference(s)` : "knowledge references not reported";
  const parts = [
    `cites ${s.workflow} ${s.execution_id.slice(0, 8)}`,
    typeof s.verdict === "string" ? s.verdict : "verdict not reported",
    typeof approval.decision === "string" ? `${approval.decision} by ${typeof approval.approver_id === "string" ? approval.approver_id : "not reported"}` : "decision not reported",
    refs,
  ];
  if (s.result_synthetic === true || s.evidence_synthetic_only === true) parts.push("test data, no evidence");
  return parts.join(" · ");
}

/** The transitions the backend allows from a status (memory/learning_center.py; the guard trigger enforces them too). */
export function proposalActions(p: Pick<LearningProposalOut, "status" | "evaluation">): LearningAction[] {
  switch (p.status) {
    case "PROPOSED":
      return ["evaluate", "reject"];
    case "EVALUATED":
      return evaluationPassed(p.evaluation) ? ["approve", "evaluate", "reject"] : ["evaluate", "reject"];
    case "APPROVED":
      return ["activate", "reject"];
    case "ACTIVE":
      return ["rollback"];
    default:
      return []; // SUPERSEDED, ROLLED_BACK, REJECTED and (Mission 41 lane H) HELD are final
  }
}

export function evaluationPassed(ev: Record<string, unknown> | null | undefined): boolean | null {
  if (!ev || typeof ev.passed !== "boolean") return null;
  return ev.passed;
}

export function evaluationChecks(ev: Record<string, unknown> | null | undefined): { check: string; passed: boolean | null }[] {
  const raw = ev?.checks;
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((c) => {
    if (!c || typeof c !== "object") return [];
    const o = c as Record<string, unknown>;
    return typeof o.check === "string" ? [{ check: o.check, passed: typeof o.passed === "boolean" ? o.passed : null }] : [];
  });
}

export function proposalTone(status: string): Tone {
  // Mission 41 lane H: HELD (stale or poisoned; final) reads as blocked
  return status === "ACTIVE" ? "ok" : status === "APPROVED" || status === "EVALUATED" || status === "PROPOSED" ? "warn" : status === "REJECTED" || status === "ROLLED_BACK" || status === "HELD" ? "bad" : "idle";
}

export const ACTION_TEXT: Record<LearningAction, { label: string; tone: "primary" | "success" | "danger"; needsReason: boolean }> = {
  evaluate: { label: "Run test evaluation", tone: "primary", needsReason: false },
  approve: { label: "Approve", tone: "success", needsReason: false },
  activate: { label: "Activate", tone: "success", needsReason: false },
  rollback: { label: "Roll back", tone: "danger", needsReason: true },
  reject: { label: "Reject", tone: "danger", needsReason: true },
};

// ---- error hints ------------------------------------------------------------------------------------------------
export const LD_ERROR_TEXT: Record<string, string> = {
  NICHE_NOT_AUTHORIZED: "That node is outside the taxonomy the platform authorized for this client.",
  NODE_RETIRED: "That taxonomy node is retired.",
  NODE_NOT_ACTIVE: "The source's taxonomy node is retired or missing, so collection stopped.",
  NODE_EXISTS: "A node with this slug already exists under the same parent.",
  NODE_HAS_ACTIVE_CHILDREN: "Retire the node's active children first (nothing is ever deleted).",
  PARENT_RETIRED: "The parent node is retired.",
  LEVEL_MISMATCH: "Levels go industry → category → subcategory → niche; a node sits exactly one level below its parent.",
  NO_CHANGE: "Nothing changed.",
  VERSION_CONFLICT: "Someone changed this record after you loaded it. Reload and try again.",
  SELF_APPROVAL: "The author or proposer cannot review or approve their own work: an independent human must decide.",
  HUMAN_REQUIRED: "This decision needs a person.",
  CONSENT_REQUIRED: "The client administrator has not recorded consent for this promotion.",
  NOT_PROMOTABLE: "Only active, independently approved client items can be proposed for sharing.",
  ALREADY_PROPOSED: "This item already has an open promotion.",
  ALREADY_SHARED: "Identical shared knowledge already exists for this node.",
  SHARED_BEFORE: "This text was shared before and its shared copy was taken back, so the same text cannot be offered a second time. To share it again, add it as a new text in new words, have it approved, and propose that one.",
  DUPLICATE: "The same knowledge already exists for this node.",
  INVALID_STATE: "The record is not in a state that allows this action.",
  PERMISSION_BASIS_REQUIRED: "A collected source needs a recorded permission basis.",
  COMPLIANCE_REQUIRED: "A real collector needs reviewed terms, a robots policy and a permission basis, and it stays disabled here.",
  ROBOTS_DISALLOWED: "The site's robots policy disallows collection: the source is refused.",
  URL_REFUSED: "The URL is refused by the SSRF rules: private, loopback, link-local, metadata and non-HTTP(S) targets are never fetched.",
  SANDBOX_CADENCE_REFUSED: "Every 30 or 60 seconds is only for tests.",
  SOURCE_NOT_ACTIVE: "The source is paused or revoked.",
  SOURCE_REVOKED: "The source is revoked.",
  SOURCE_NOT_MANUAL: "Manual entries need an active manual source.",
  ENTRIES_REQUIRED: "A manual source collects only the entries you paste.",
  ENTRIES_NOT_ALLOWED: "Only a manual source accepts pasted entries.",
  RATE_LIMITED: "The source's rate limit or minimum interval is reached. Try again later.",
  COLLECTOR_DISABLED: "Real collectors are disabled here: nothing is fetched from the internet.",
  EVALUATION_REQUIRED: "Run the test evaluation first.",
  EVALUATION_FAILED: "The test evaluation did not pass every check, so the proposal cannot be approved.",
  APPROVAL_REQUIRED: "Only an approved proposal can be activated.",
  APPROVER_REQUIRED: "This needs an administrator or an approver of the client who did not propose it.",
  NOT_CONVERTIBLE:
    "Only what was learned about a topic, or a performance report or improvement proposal with a usable result, can start a strategy proposal.",
  SOURCE_NOT_APPROVED: "The report has no independent GO decision yet: an approver who did not request it must approve it first.",
  SECRET_REFUSED: "That text looks like a credential, so it was not stored.",
  CLIENT_ADMIN_REQUIRED: "This change needs an administrator of the client.",
  PLATFORM_ADMIN_REQUIRED: "This needs a platform administrator.",
  PLATFORM_SCOPE_REQUIRED: "Platform administration needs a tenant-wide membership in the platform operator tenant.",
  ADMIN_SCOPE_REQUIRED: "Client administration needs a tenant-wide membership (no brand).",
  SCOPE_DENIED: "Your account has no access to that client or brand.",
  FORBIDDEN: "Your account may not do that; a read-only account can only look here.",
  RLS_DENIED: "The database row-level security policy refused this change.",
  CONSTRAINT_VIOLATION: "A database constraint refused this change.",
  STATE_REFUSED: "The database refused this state change.",
  NOT_FOUND: "Not found in this scope.",
  VALIDATION_FAILED: "The system rejected the input.",
  AUDIT_UNAVAILABLE: "The audit chain is unavailable, so nothing was changed. Retry later.",
};

export function ldExplain(e: unknown): { code: string; message: string; hint: string | null; correlationId: string | null } {
  if (e instanceof SandboxApiError) return { code: e.errorCode, message: e.message, hint: LD_ERROR_TEXT[e.errorCode] ?? null, correlationId: e.correlationId };
  return { code: "UNKNOWN", message: e instanceof Error ? e.message : "Unknown error", hint: null, correlationId: null };
}
