/**
 * Mission 41 Lane D (operator-approved beyond RC4; sandbox, pre-T00): unit tests of the category-intelligence console
 * helpers (Node only, no page). The helpers mirror backend rules for early feedback; the backend stays the authority,
 * so these tests pin the mirror, not the policy.
 */
import { expect, test } from "@playwright/test";
import type { KnowledgeReference, TaxonomyNodeOut } from "../src/contracts/generated";
import { validateWire } from "../src/contracts/validate";
import {
  CELL_TEXT,
  LD_ERROR_TEXT,
  ancestorsOf,
  buildTree,
  candidateText,
  childLevel,
  evaluationChecks,
  evaluationPassed,
  filterNodes,
  flattenTree,
  groupReferences,
  joinUses,
  knowledgeFreshnessText,
  knowledgeFreshnessTone,
  knowledgeRunSummary,
  ldExplain,
  levelCounts,
  levelTitle,
  matrixCell,
  moveTargets,
  nicheErrors,
  nodeFormErrors,
  parseEntries,
  parseKeywords,
  parseTopicMix,
  proposalActions,
  qs,
  referenceTitle,
  reviewTone,
  sameDraft,
  seg,
  slugify,
  sourceFormErrors,
  strippedText,
  templateCheck,
  toggleNiche,
  usageText,
  weightErrors,
  type SourceForm,
} from "../src/lib/category-intel";
import { NAV_GROUPS, findNav } from "../src/lib/nav";
import { SandboxApiError } from "../src/lib/sandbox-client";

let n = 0;
function node(level: string, name: string, parent: TaxonomyNodeOut | null, extra: Partial<TaxonomyNodeOut> = {}): TaxonomyNodeOut {
  n += 1;
  const id = `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
  return {
    node_id: id,
    parent_id: parent?.node_id ?? null,
    level,
    slug: slugify(name),
    name,
    keywords: [],
    status: "active",
    effective_status: "active",
    version: 1,
    path_label: parent ? `${parent.path_label} › ${name}` : name,
    ...extra,
  };
}

const food = node("industry", "Food & Drink", null);
const baking = node("category", "Baking", food);
const bread = node("subcategory", "Bread", baking, { keywords: ["levain", "crumb"] });
const sourdough = node("niche", "Sourdough", bread);
const pastry = node("subcategory", "Pastry", baking);
const finance = node("industry", "Finance", null);
const forex = node("category", "Forex", finance, { status: "retired", effective_status: "retired" });
const ALL = [sourdough, finance, bread, food, pastry, baking, forex];

test.describe("request helpers", () => {
  test("seg accepts the proxy's segment alphabet only; qs drops empty values", () => {
    expect(seg("tenant-a_1.x")).toBe("tenant-a_1.x");
    expect(seg(sourdough.node_id)).toBe(sourdough.node_id);
    for (const bad of ["", "a/b", "a:b", "../x", "a b", "x".repeat(129)]) {
      expect(() => seg(bad)).toThrow(SandboxApiError);
    }
    expect(qs({ brand_id: "b1", tenant_id: null, node_id: undefined, q: "", include_retired: true, limit: 200 })).toBe("?brand_id=b1&include_retired=true&limit=200");
    expect(qs({ a: null })).toBe("");
  });

  test("error hints cover the Lane D codes and keep the backend message", () => {
    const e = ldExplain(new SandboxApiError("the node is not inside", 403, "NICHE_NOT_AUTHORIZED", "cid-1", false));
    expect(e).toEqual({ code: "NICHE_NOT_AUTHORIZED", message: "the node is not inside", hint: LD_ERROR_TEXT.NICHE_NOT_AUTHORIZED, correlationId: "cid-1" });
    for (const code of ["SELF_APPROVAL", "COLLECTOR_DISABLED", "URL_REFUSED", "EVALUATION_FAILED", "CONSENT_REQUIRED", "SHARED_BEFORE", "RLS_DENIED"]) expect(LD_ERROR_TEXT[code]).toBeTruthy();
    expect(ldExplain(new Error("boom"))).toEqual({ code: "UNKNOWN", message: "boom", hint: null, correlationId: null });
  });
});

test.describe("taxonomy", () => {
  test("levels, slugs and keywords mirror core/taxonomy.py", () => {
    expect(childLevel("industry")).toBe("category");
    expect(childLevel("subcategory")).toBe("niche");
    expect(childLevel("niche")).toBeNull();
    expect(childLevel("other")).toBeNull();
    expect(slugify("Food & Drink")).toBe("food-and-drink");
    expect(slugify("  Crème Brûlée!! ")).toBe("creme-brulee");
    expect(slugify("x".repeat(80))).toHaveLength(63);
    const k = parseKeywords("Levain, levain;  Open   Crumb\n\nhydration");
    expect(k).toEqual({ keywords: ["levain", "open crumb", "hydration"], errors: [] });
    expect(parseKeywords("y".repeat(61)).errors).toHaveLength(1);
    expect(parseKeywords(Array.from({ length: 41 }, (_, i) => `k${i}`).join(",")).errors[0]).toContain("At most 40");
  });

  test("node form: parent level, retired parent, slug and name", () => {
    const f = { level: "category", parent_id: food.node_id, slug: "baking", name: "Baking", description: "" };
    expect(nodeFormErrors(f, food)).toEqual([]);
    expect(nodeFormErrors({ ...f, parent_id: null }, null)[0]).toContain("needs a parent industry");
    expect(nodeFormErrors(f, baking).join(" ")).toContain("LEVEL_MISMATCH");
    expect(nodeFormErrors({ ...f, level: "subcategory", parent_id: forex.node_id }, forex).join(" ")).toContain("above it is retired");
    expect(nodeFormErrors({ ...f, level: "industry", parent_id: food.node_id }, food).join(" ")).toContain("An industry has no parent");
    expect(nodeFormErrors({ ...f, slug: "Bad Slug" }, food).join(" ")).toContain("Slug");
    expect(nodeFormErrors({ ...f, name: " " }, food).join(" ")).toContain("Name");
    expect(nodeFormErrors({ ...f, level: "planet" }, food).join(" ")).toContain("Level");
  });

  test("tree: sorted siblings, depth, orphans as roots, collapse, cycles cut", () => {
    const tree = buildTree(ALL);
    expect(tree.map((t) => t.node.name)).toEqual(["Finance", "Food & Drink"]);
    const rows = flattenTree(tree);
    expect(rows.map((r) => `${r.depth}:${r.node.name}`)).toEqual(["0:Finance", "1:Forex", "0:Food & Drink", "1:Baking", "2:Bread", "3:Sourdough", "2:Pastry"]);
    expect(flattenTree(tree, new Set([baking.node_id])).map((r) => r.node.name)).toEqual(["Finance", "Forex", "Food & Drink", "Baking"]);
    const orphan = node("niche", "Orphan", null, { parent_id: "00000000-0000-4000-8000-999999999999" });
    expect(buildTree([orphan]).map((t) => t.depth)).toEqual([0]);
    const a = node("category", "A", null);
    const b = node("category", "B", a);
    const loop = [{ ...a, parent_id: b.node_id }, b];
    // both point at each other (never produced by the backend): shown once each, no infinite loop, nothing vanishes
    expect(flattenTree(buildTree(loop)).map((r) => `${r.depth}:${r.node.name}`)).toEqual(["0:A", "1:B"]);
  });

  test("filter keeps ancestors of a match; retired nodes can be hidden", () => {
    expect(filterNodes(ALL, "crumb").map((x) => x.name).sort()).toEqual(["Baking", "Bread", "Food & Drink"]);
    expect(filterNodes(ALL, "", false).some((x) => x.node_id === forex.node_id)).toBe(false);
    expect(filterNodes(ALL, "")).toHaveLength(ALL.length);
  });

  test("move targets are active nodes of the parent level, never the current parent", () => {
    expect(moveTargets(ALL, sourdough).map((x) => x.name)).toEqual(["Pastry"]);
    expect(moveTargets(ALL, baking).map((x) => x.name)).toEqual(["Finance"]);
    expect(moveTargets(ALL, food)).toEqual([]);
  });

  test("level counts: a level the backend left out is not reported, never 0", () => {
    expect(levelCounts({ industry: 2, category: 0 })).toEqual([
      { level: "industry", count: 2 },
      { level: "category", count: 0 },
      { level: "subcategory", count: null },
      { level: "niche", count: null },
    ]);
    expect(levelCounts(null).every((c) => c.count === null)).toBe(true);
  });
});

test.describe("client authorization matrix", () => {
  const byId = new Map(ALL.map((x) => [x.node_id, x]));
  test("ancestors walk to the root", () => {
    expect(ancestorsOf(sourdough.node_id, byId)).toEqual([bread.node_id, baking.node_id, food.node_id]);
  });
  test("direct, inherited, partial and none", () => {
    const industry = [{ node_id: food.node_id, authorization_id: "a1" }];
    expect(matrixCell(food.node_id, industry, byId)).toEqual({ state: "direct", direct: "a1", below: 0 });
    expect(matrixCell(baking.node_id, industry, byId).state).toBe("inherited");
    const niche = [{ node_id: sourdough.node_id, authorization_id: "a2" }];
    expect(matrixCell(baking.node_id, niche, byId)).toEqual({ state: "partial", direct: null, below: 1 });
    expect(matrixCell(finance.node_id, niche, byId).state).toBe("none");
    expect(CELL_TEXT.none).toBe("—");
  });
});

test.describe("brand niches", () => {
  test("toggle keeps one primary; errors mirror set_brand_niches", () => {
    let d = { node_ids: [] as string[], primary_node_id: null as string | null };
    d = toggleNiche(d, "n1");
    expect(d).toEqual({ node_ids: ["n1"], primary_node_id: "n1" });
    d = toggleNiche(d, "n2");
    expect(d.primary_node_id).toBe("n1");
    d = toggleNiche(d, "n1");
    expect(d).toEqual({ node_ids: ["n2"], primary_node_id: "n2" });
    expect(toggleNiche(d, "n2")).toEqual({ node_ids: [], primary_node_id: null });
    const ok = new Set(["n1", "n2"]);
    expect(nicheErrors({ node_ids: ["n1", "n2"], primary_node_id: "n1" }, 12, ok)).toEqual([]);
    expect(nicheErrors({ node_ids: ["n1", "n1"], primary_node_id: "n1" }, 12, ok).join(" ")).toContain("once");
    expect(nicheErrors({ node_ids: ["n1", "n2"], primary_node_id: null }, 1, ok).join(" ")).toContain("At most 1");
    expect(nicheErrors({ node_ids: ["n1"], primary_node_id: "n2" }, 12, ok).join(" ")).toContain("primary");
    expect(nicheErrors({ node_ids: ["n9"], primary_node_id: "n9" }, 12, ok).join(" ")).toContain("NICHE_NOT_AUTHORIZED");
    expect(sameDraft({ node_ids: ["a", "b"], primary_node_id: "a" }, { node_ids: ["b", "a"], primary_node_id: "a" })).toBe(true);
    expect(sameDraft({ node_ids: ["a"], primary_node_id: "a" }, { node_ids: ["a"], primary_node_id: null })).toBe(false);
  });
});

test.describe("knowledge levels and references", () => {
  test("candidate counts: not requested vs not reported vs a reported 0", () => {
    expect(candidateText({ shared: 0, client: null }, "shared")).toBe("0");
    expect(candidateText({ shared: 0, client: null }, "client")).toBe("not requested");
    expect(candidateText({ shared: 0, client: null }, "brand")).toBe("not reported");
    expect(candidateText(null, "shared")).toBe("not reported");
  });

  test("labels: freshness, review state, usage, level", () => {
    expect(knowledgeFreshnessTone("fresh")).toBe("ok");
    expect(knowledgeFreshnessTone("stale")).toBe("bad");
    expect(knowledgeFreshnessText("unknown")).toBe("Undated");
    expect(knowledgeFreshnessText(null)).toBe("not reported");
    expect(reviewTone("unreviewed")).toBe("warn");
    expect(reviewTone("approved")).toBe("ok");
    expect(reviewTone("withdrawn")).toBe("bad");
    expect(usageText("context_only")).toContain("not approved for claims");
    expect(usageText(undefined)).toBe("not reported");
    expect(levelTitle("client")).toBe("Private client intelligence");
    expect(levelTitle(null)).toBe("not reported");
  });

  test("references are grouped by level and withheld titles are explained", () => {
    const ref = (level: string, usage: string, title: string | null): KnowledgeReference => ({
      step_id: "s1",
      usage,
      purpose: "topic_selection",
      level,
      item_ref: `${level}:x`,
      item_id: "i",
      title,
      claim_support: false,
      synthetic: true,
      composer_version: "m41-ld-composer-v1",
      node_path: "Food & Drink › Baking",
      source_label: "Fixture",
    });
    const refs = [ref("brand", "cited", "Starter care"), ref("shared", "cited", null), ref("client", "provided", "Note")];
    expect(groupReferences(refs).map((g) => g.level)).toEqual(["shared", "client", "brand"]);
    expect(groupReferences([])).toEqual([]);
    const again = [refs[0], { ...refs[0], step_id: "s2", purpose: "script" }, { ...refs[0], step_id: "s2", usage: "provided" }];
    expect(joinUses(again).map((r) => [r.usage, r.purposes, r.steps])).toEqual([
      ["cited", ["topic_selection", "script"], 2],
      ["provided", ["topic_selection"], 1],
    ]);
    expect(referenceTitle(refs[1])).toBe("Shared item · Food & Drink › Baking");
    expect(referenceTitle({ ...refs[0], title: null })).toBe("Brand memory item · Fixture");
    expect(referenceTitle(refs[2])).toBe("Note");
  });

  test("promotion identifier summary never invents a count", () => {
    expect(strippedText([{ kind: "email", count: 2 }, { kind: "client_name", count: 1 }])).toBe("removed: 2 email, 1 client name");
    expect(strippedText([])).toBe("no identifier found to remove");
    expect(strippedText(null)).toBe("identifier removal not reported");
  });

  test("a why-this-topic response shape passes the wire check", () => {
    const body = {
      execution_id: "e",
      tenant_id: "t",
      brand_id: "b",
      status: "AWAITING_APPROVAL",
      rationale: "x",
      rationale_method: "deterministic",
      counts: { context: 1, provided: 0, cited: 2 },
      references: [{ step_id: "s", item_ref: "shared:1", created_at: "2026-12-24T10:00:00.000Z" }],
      synthetic: true,
      label: "Mission 41 Lane D (operator-approved beyond RC4)",
    };
    expect(validateWire(body)).toEqual({ ok: true });
  });
});

test.describe("knowledge sources", () => {
  const base: SourceForm = {
    level: "client",
    node_id: sourdough.node_id,
    name: "Bakery newsletter",
    collector: "fixture",
    url: "",
    permission_basis: "client_supplied",
    terms_url: "",
    terms_reviewed: false,
    robots_policy: "not_applicable",
  };
  test("source form mirrors create_source", () => {
    expect(sourceFormErrors(base)).toEqual([]);
    expect(sourceFormErrors({ ...base, permission_basis: "" }).join(" ")).toContain("PERMISSION_BASIS_REQUIRED");
    expect(sourceFormErrors({ ...base, level: "shared" }).join(" ")).toContain("client-supplied");
    expect(sourceFormErrors({ ...base, robots_policy: "disallowed" }).join(" ")).toContain("does not allow reading");
    expect(sourceFormErrors({ ...base, url: "ftp://x.example/feed" }).join(" ")).toContain("http");
    expect(sourceFormErrors({ ...base, node_id: "" }).join(" ")).toContain("taxonomy node");
    const real = { ...base, collector: "rss" as const, url: "https://news.example.com/feed.xml" };
    expect(sourceFormErrors(real).join(" ")).toContain("COMPLIANCE_REQUIRED");
    expect(sourceFormErrors({ ...real, terms_url: "https://news.example.com/terms", terms_reviewed: true, robots_policy: "allowed" })).toEqual([]);
  });

  test("run summary: a failure shows its code, never a zero count", () => {
    expect(knowledgeRunSummary({ status: "failed", new_count: 0, duplicate_count: 0, rejected_count: 0, quarantined_count: 0, error_code: "COLLECTOR_DISABLED" })).toBe("Failed: COLLECTOR_DISABLED");
    expect(knowledgeRunSummary({ status: "failed", new_count: 0, duplicate_count: 0, rejected_count: 0, quarantined_count: 0, error_code: null })).toBe("Failed: error not reported");
    expect(knowledgeRunSummary({ status: "completed", new_count: 5, duplicate_count: 0, rejected_count: 1, quarantined_count: 0 })).toBe("5 new · 0 duplicate · 1 rejected · 0 quarantined");
  });

  test("manual entries: title line then content, blank-line separated", () => {
    const p = parseEntries("Feeding schedule\nFeed twice a day.\n\nHydration\nAround 75 percent.\n");
    expect(p).toEqual({ entries: [{ title: "Feeding schedule", content: "Feed twice a day." }, { title: "Hydration", content: "Around 75 percent." }], errors: [] });
    expect(parseEntries("Only a title").errors[0]).toContain("content");
    expect(parseEntries("   ").errors[0]).toContain("at least one");
  });
});

test.describe("Learning Center", () => {
  test("weights mirror check_weights", () => {
    expect(weightErrors({ relevance: 0.6, freshness: 0.2, level_brand: 0.2, level_client: 0.15, level_shared: 0.1 })).toEqual([]);
    expect(weightErrors({ relevance: 0, freshness: 0.2, level_brand: 0.2, level_client: 0.15, level_shared: 0.1 }).join(" ")).toContain("greater than 0");
    expect(weightErrors({ relevance: 1.5, freshness: 0.2, level_brand: 0.2, level_client: 0.15, level_shared: 0.1 }).join(" ")).toContain("between 0 and 1");
    expect(weightErrors({ relevance: 0.6 })).toHaveLength(4);
  });

  test("template: hard limits vs evaluation warnings", () => {
    expect(templateCheck("Write about {topic} for {audience} on {platform}.")).toEqual({ errors: [], warnings: [], placeholders: ["audience", "platform", "topic"] });
    expect(templateCheck("short").errors).toHaveLength(1);
    const w = templateCheck("A long enough template about {subject} and more text here.");
    expect(w.errors).toEqual([]);
    expect(w.warnings.join(" ")).toContain("{topic}");
    expect(w.warnings.join(" ")).toContain("{subject}");
  });

  test("topic mix: snake_case keys, 1-12 topics, shares should sum to 1", () => {
    expect(parseTopicMix("starter_care: 0.4\nother=0.6")).toEqual({ mix: { starter_care: 0.4, other: 0.6 }, errors: [], warnings: [] });
    expect(parseTopicMix("Starter Care: 1").errors.join(" ")).toContain("small letters");
    expect(parseTopicMix("a: 0.5\na: 0.5").errors.join(" ")).toContain("twice");
    expect(parseTopicMix("a: 0.3\nb: 0.3").warnings.join(" ")).toContain("sum to 1");
    expect(parseTopicMix("a: 1.5").warnings.join(" ")).toContain("between 0 and 1");
    expect(parseTopicMix("").errors.join(" ")).toContain("1–12");
    expect(parseTopicMix("a 0.5").errors[0]).toContain("topic_key: share");
  });

  test("allowed transitions follow the status machine; a failed evaluation cannot be approved", () => {
    expect(proposalActions({ status: "PROPOSED", evaluation: null })).toEqual(["evaluate", "reject"]);
    expect(proposalActions({ status: "EVALUATED", evaluation: { passed: true } })).toEqual(["approve", "evaluate", "reject"]);
    expect(proposalActions({ status: "EVALUATED", evaluation: { passed: false } })).toEqual(["evaluate", "reject"]);
    expect(proposalActions({ status: "APPROVED", evaluation: { passed: true } })).toEqual(["activate", "reject"]);
    expect(proposalActions({ status: "ACTIVE", evaluation: { passed: true } })).toEqual(["rollback"]);
    for (const s of ["SUPERSEDED", "ROLLED_BACK", "REJECTED"]) expect(proposalActions({ status: s, evaluation: null })).toEqual([]);
    expect(evaluationPassed(null)).toBeNull();
    expect(evaluationPassed({ passed: "yes" })).toBeNull();
    expect(evaluationChecks({ checks: [{ check: "no_metric_regression", passed: false }, { nope: 1 }, "x"] })).toEqual([{ check: "no_metric_regression", passed: false }]);
  });
});

test.describe("navigation (delimited Lane D group)", () => {
  test("one Category Intelligence group; longest prefix stays correct", () => {
    const g = NAV_GROUPS.filter((x) => x.label === "Category Intelligence");
    expect(g).toHaveLength(1);
    expect(g[0].items.map((i) => i.href)).toEqual(["/platform/taxonomy", "/platform/taxonomy/authorizations", "/platform/feed", "/platform/library", "/platform/sources", "/platform/guides", "/platform/knowledge", "/workspace/niches", "/workspace/strategy", "/platform/strategies", "/intelligence/center", "/intelligence/company", "/intelligence/feed", "/intelligence/library", "/intelligence/sources", "/intelligence/guides", "/intelligence/competitors", "/intelligence/playground", "/intelligence/knowledge", "/intelligence/claims", "/intelligence/withdrawn", "/intelligence/why", "/intelligence/agents", "/intelligence/work", "/intelligence/brain", "/intelligence/feedback", "/learning"]);
    expect(findNav("/platform/taxonomy/authorizations")?.entry.href).toBe("/platform/taxonomy/authorizations");
    expect(findNav("/platform/taxonomy")?.entry.href).toBe("/platform/taxonomy");
    expect(findNav("/platform")?.entry.href).toBe("/platform");
    expect(findNav("/workspace/niches")?.entry.href).toBe("/workspace/niches");
    expect(findNav("/workspace")?.entry.href).toBe("/workspace");
    expect(findNav("/intelligence/knowledge")?.entry.href).toBe("/intelligence/knowledge");
    expect(findNav("/intelligence")?.entry.href).toBe("/intelligence");
  });
});
