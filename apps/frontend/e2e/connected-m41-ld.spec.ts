/**
 * Mission 41 Lane D (operator-approved beyond RC4; sandbox, pre-T00): the category-intelligence pages against the
 * hermetic fixture backend (project "connected-fixtures"). Taxonomy manager, client authorization matrix, brand niche
 * selection, the composer preview, "why this topic" and the Learning Center: every action must reach the BFF with the
 * documented method, path and body, role-gated controls stay disabled with their reason, and nothing leaves loopback.
 * Fixtures are synthetic; none of this is backend evidence (the backend behaviour is covered by the backend tests).
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_ADMIN, CTX_APPROVER, CTX_EDITOR, CTX_VIEWER, err, installM37, m37Gets, posts, type Call, type Reply } from "./fixtures/m37-backend";

const T = "2026-12-24T09:00:00.000Z";
const LABEL = "Mission 41 Lane D (operator-approved beyond RC4)";
const TEN = "fx-client-a";
const BR = "fx-brand-a";
const FOOD = "10000000-0000-4000-8000-000000000001";
const BAKING = "10000000-0000-4000-8000-000000000002";
const BREAD = "10000000-0000-4000-8000-000000000003";
const SOUR = "10000000-0000-4000-8000-000000000004";
const FIN = "10000000-0000-4000-8000-000000000005";
const FOREX = "10000000-0000-4000-8000-000000000006";
const EXEC = "20000000-0000-4000-8000-000000000001";

function tnode(node_id: string, level: string, name: string, parent_id: string | null, path_label: string, over: Record<string, unknown> = {}) {
  return {
    node_id, parent_id, level, slug: name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""), name, description: null, keywords: [], status: "active",
    effective_status: "active", version: 1, sandbox_seed: "m41-ld-sandbox-v1", path: [], path_label, created_by: "fx-admin", created_at: T, updated_by: null,
    updated_at: T, retired_by: null, retired_at: null, ...over,
  };
}
const N = {
  food: tnode(FOOD, "industry", "Food & Drink", null, "Food & Drink"),
  baking: tnode(BAKING, "category", "Baking", FOOD, "Food & Drink › Baking"),
  bread: tnode(BREAD, "subcategory", "Bread", BAKING, "Food & Drink › Baking › Bread", { keywords: ["levain"] }),
  sour: tnode(SOUR, "niche", "Sourdough", BREAD, "Food & Drink › Baking › Bread › Sourdough"),
  fin: tnode(FIN, "industry", "Finance", null, "Finance"),
  forex: tnode(FOREX, "category", "Forex", FIN, "Finance › Forex"),
};
const NODES = { nodes: Object.values(N), counts: { industry: 2, category: 2, subcategory: 1, niche: 1 }, sandbox_seed_nodes: 6, label: LABEL };
const AUTH_A = { authorization_id: "fx-authz-1", tenant_id: TEN, node_id: FOOD, granted_by: "fx-admin", granted_at: T, reason: "pilot client", path_label: "Food & Drink", effective_status: "active" };
const MATRIX = {
  clients: [
    { tenant_id: TEN, name: TEN, display_name: "Fixture Client A", status: "active" },
    { tenant_id: "fx-client-b", name: "fx-client-b", display_name: "Fixture Client B", status: "active" },
  ],
  authorizations: [AUTH_A],
  nodes: [N.food, N.baking, N.fin, N.forex],
  label: LABEL,
};
const CLIENT_TAX = { tenant_id: TEN, authorizations: [AUTH_A], nodes: [N.food, N.baking, N.bread, N.sour].map((x) => ({ ...x, authorization_id: "fx-authz-1" })), label: LABEL };
const SEL = { selection_id: "fx-sel-1", node_id: BREAD, is_primary: true, selected_by: "fx-editor", selected_at: T, node: N.bread, usable: true, unusable_reason: null };
const NICHES = { tenant_id: TEN, brand_id: BR, selections: [SEL], available: [N.food, N.baking, N.bread, N.sour], max_selections: 12, active_knowledge_grants: 1, changes: null, label: LABEL };
const DETAIL = { ...N.baking, children: [N.bread], versions: [{ version: 1, action: "created", parent_id: FOOD, level: "category", slug: "baking", name: "Baking", status: "active", actor_id: "fx-admin", reason: "sandbox seed", created_at: T }] };

const RUN = {
  attempt: 1, automation_id: null, brand_id: BR, correlation_id: "fx-corr-1", created_at: T, duration_ms: null, error_code: null, id: EXEC, kind: "workflow", origin: "simulated",
  parent: null, published_externally: false, state: "waiting_approval", stored_status: null, test_run: false, title: "Starter care in winter", trigger: null, updated_at: T, workflow: "W12",
};
const EXECUTIONS = { counts: [], items: [{ ...RUN, id: "frame", kind: "automation", title: "The frame around it" }, RUN], next_cursor: null };
function ref(level: string, usage: string, title: string | null, over: Record<string, unknown> = {}) {
  return {
    step_id: "s3", role_id: "A14", capability_id: "C018", usage, purpose: "topic_selection", level, item_ref: `${level}:${usage}`, item_id: `fx-item-${level}`, title,
    node_id: SOUR, node_path: N.sour.path_label, source_label: "Fixture source", source_kind: level === "shared" ? "platform_source" : "manual", permission_basis: "licensed",
    freshness: "fresh", claim_support: level !== "brand", synthetic: true, score: 0.8, distance: 0.2, composer_version: "m41-ld-composer-v1", created_at: T, ...over,
  };
}
const WHY = {
  execution_id: EXEC, tenant_id: TEN, brand_id: BR, status: "AWAITING_APPROVAL", workflow_id: "W12", topic: "sourdough starter care",
  selected: { idea_id: "fx-idea-1", title: "Starter care in winter", selection_reason: "fits the brand's primary niche" },
  rationale: "The objective's topic is 'sourdough starter care'. Knowledge used by the steps: shared industry knowledge (1 reference(s): Food & Drink › Baking › Bread › Sourdough).",
  rationale_method: "deterministic summary of recorded references (no model)",
  references: [ref("shared", "cited", null), ref("client", "cited", "Our hydration notes"), ref("brand", "provided", "Brand voice note", { claim_support: false })],
  counts: { context: 0, provided: 1, cited: 2 }, synthetic: true, label: LABEL,
};

const W = { relevance: 0.6, freshness: 0.2, level_brand: 0.2, level_client: 0.15, level_shared: 0.1 };
function proposal(id: string, status: string, over: Record<string, unknown> = {}) {
  return {
    proposal_id: id, tenant_id: TEN, scope_level: "brand", brand_id: BR, node_id: null, kind: "retrieval_weighting", target_key: "composer.weights", version: 1,
    payload: { weights: W }, payload_sha256: "a".repeat(64), rationale: "favour fresher brand knowledge", status, proposed_by: "fx-other", proposed_at: T, evaluation: null,
    evaluation_label: "SYNTHETIC offline evaluation (never real evidence)", evaluation_synthetic: true, counts_as_evidence: false, evaluated_at: null, approved_by: null,
    approved_at: null, activated_by: null, activated_at: null, previous_proposal_id: null, superseded_at: null, rolled_back_by: null, rolled_back_at: null,
    rollback_reason: null, rejected_by: null, rejected_at: null, reject_reason: null, source_memory_proposal_id: null, auto_apply: false, fine_tuning: false,
    restored: null, superseded: null, may_decide: false, why_not: "NOT_OPEN", ...over,
  };
}
const PASSED = { benchmark_id: "m41-ld-synthetic-v1", synthetic: true, counts_as_evidence: false, passed: true, checks: [{ check: "weights_complete_and_bounded", passed: true }, { check: "no_metric_regression", passed: true }], metrics: {} };
const PROPOSALS = {
  scope_level: "brand", tenant_id: TEN, brand_id: BR,
  proposals: [
    proposal("fx-lp-1", "PROPOSED", { version: 3 }),
    proposal("fx-lp-2", "EVALUATED", { version: 2, evaluation: PASSED, evaluated_at: T, may_decide: true, why_not: null }),
    proposal("fx-lp-3", "ACTIVE", { version: 1, evaluation: PASSED, evaluated_at: T, approved_by: "fx-approver-2", approved_at: T, activated_by: "fx-approver-2", activated_at: T }),
  ],
  active_weights: { relevance: 0.7, freshness: 0.3, level_brand: 0.25, level_client: 0.2, level_shared: 0.05 }, active_weights_source: `learning:brand:${BR}:v1`,
  benchmark_id: "m41-ld-synthetic-v1", fine_tuning: false, cross_client_learning: false, label: LABEL,
};
const BENCH = { benchmark_id: "m41-ld-synthetic-v1", benchmark_sha256: "b".repeat(64), synthetic: true, counts_as_evidence: false, cases: [{ case_id: "fx-case-1" }], default_weights: W, label: LABEL };
const COMPOSED = {
  tenant_id: TEN, brand_id: BR, composer_version: "m41-ld-composer-v1", query_sha256: "c".repeat(64), levels: ["shared", "client"],
  niches: [{ node_id: BREAD, path_label: N.bread.path_label, is_primary: true }], grants: [{ grant_id: "fx-grant-1", node_id: null }],
  candidates: { shared: 2, client: 1, brand: null },
  items: [
    {
      item_ref: "shared:fx-s1", item_id: "fx-s1", level: "shared", title: "Winter starter care", content: "Keep the starter warm.", relevance: 0.7, distance: 0.3, score: 0.82,
      usage: "claim_support", claim_support: true, synthetic: true,
      provenance: {
        level: "shared", node_id: SOUR, node_path: N.sour.path_label, source_label: "Fixture platform source", source_kind: "platform_source", permission_basis: "licensed",
        access_basis: "client_authorization:fx-authz-1", freshness: "fresh", published_at: T, collected_at: T, expires_at: null, review_state: "approved", synthetic: true,
      },
    },
  ],
  search: { mode: "words", reason: null, test_vectors: false },
  quarantined: [], weights: W, weights_source: "default", embedding_space: "synthetic-hash-v1", synthetic_embeddings: true, label: LABEL,
};

const PROMOS = {
  label: LABEL,
  promotions: [
    {
      promotion_id: "fx-promo-1", tenant_id: TEN, node_id: SOUR, node_path: N.sour.path_label, title: "Hydration notes (anonymised)", content: "Higher hydration needs a stronger starter.",
      status: "consented", proposed_by: "fx-editor", proposed_at: T, consent_by: "fx-client-admin", consent_at: T, consent_statement: "We agree to share this anonymised note.",
      stripped: [{ kind: "email", count: 1 }],
    },
    { promotion_id: "fx-promo-2", tenant_id: TEN, node_id: SOUR, node_path: N.sour.path_label, title: "Oven notes", content: "Bake covered first.", status: "proposed", proposed_by: "fx-editor", proposed_at: T, consent_by: null, consent_at: null, stripped: [] },
  ],
};
const SHARED = {
  label: LABEL, scope: "platform",
  items: [
    {
      item_id: "fx-shared-1", node_id: SOUR, node_path: N.sour.path_label, title: "Winter starter care", content: "Keep the starter warm.", source_kind: "platform_source", source_label: "Fixture platform source",
      permission_basis: "licensed", review_state: "unreviewed", status: "active", synthetic: true, created_at: T, collected_at: T, published_at: null, expires_at: null,
    },
  ],
};
const PLATFORM_SOURCES = { label: LABEL, level: "shared", network_access: false, sources: [], tenant_id: "platform-operator" };

function gets(ctx: unknown): Record<string, unknown> {
  return {
    ...m37Gets(ctx),
    "platform/taxonomy/nodes": NODES,
    [`platform/taxonomy/nodes/${BAKING}`]: DETAIL,
    "platform/taxonomy/authorizations": MATRIX,
    [`clients/${TEN}/taxonomy`]: CLIENT_TAX,
    [`clients/${TEN}/brands/${BR}/niches`]: NICHES,
    executions: EXECUTIONS,
    [`category-knowledge/executions/${EXEC}/why`]: WHY,
    "learning/benchmark": BENCH,
    "learning/proposals": PROPOSALS,
    "platform/knowledge/promotions": PROMOS,
    "platform/knowledge/shared": SHARED,
    "platform/knowledge/sources": PLATFORM_SOURCES,
  };
}

function backend(ctx: { roles: string[] }) {
  return (c: Call): Reply => {
    const admin = ctx.roles.includes("platform_admin");
    if (c.path.startsWith("platform/taxonomy") && !admin) return err(403, "PLATFORM_ADMIN_REQUIRED", "role 'platform_admin' required");
    if (c.method === "POST" && c.path === "platform/taxonomy/nodes") {
      const b = c.body as Record<string, unknown>;
      return { status: 201, body: tnode("10000000-0000-4000-8000-000000000099", String(b.level), String(b.name), null, String(b.name)) };
    }
    if (c.method === "POST" && c.path === `platform/taxonomy/nodes/${BAKING}/retire`) return { body: { ...N.baking, status: "retired", effective_status: "retired", version: 2 } };
    if (c.method === "POST" && c.path === "platform/clients/fx-client-b/taxonomy") return { status: 201, body: { authorization_id: "fx-authz-2", tenant_id: "fx-client-b", node_id: FOOD, created: true, node: N.food } };
    if (c.method === "PUT" && c.path === `clients/${TEN}/brands/${BR}/niches`) return { body: { ...NICHES, changes: { added: [SOUR], removed: [] } } };
    if (c.method === "POST" && c.path === "category-knowledge/compose") return { body: COMPOSED };
    if (c.method === "POST" && c.path === `platform/clients/${TEN}/promotions/fx-promo-1/review`) return { body: { promotion_id: "fx-promo-1", shared_item_id: "fx-shared-9", status: "approved" } };
    if (c.method === "POST" && c.path === "category-knowledge/url-check") {
      const url = String((c.body as Record<string, unknown>).url);
      return { body: { url, allowed: false, host: null, reason_code: "IP_LITERAL_REFUSED", message: "numeric host forms are refused", dns_checked: false, network_calls: 0 } };
    }
    if (c.method === "POST" && c.path.startsWith("learning/proposals/")) {
      const [, , id, action] = c.path.split("/");
      const status = { evaluate: "EVALUATED", approve: "APPROVED", activate: "ACTIVE", rollback: "ROLLED_BACK", reject: "REJECTED" }[action] ?? "PROPOSED";
      return { body: proposal(id, status, { evaluation: PASSED }) };
    }
    if (c.method === "POST" && c.path === "learning/proposals") return { status: 201, body: proposal("fx-lp-9", "PROPOSED", { version: 4, payload: (c.body as Record<string, unknown>).payload }) };
    if (c.method === "GET" && c.path.startsWith("category-knowledge/executions/") && c.path !== `category-knowledge/executions/${EXEC}/why`) return err(404, "NOT_FOUND", "execution not found in this brand");
    return undefined;
  };
}

async function open(page: Page, path: string, ctx: { roles: string[] } & Record<string, unknown> = CTX_EDITOR, over: Record<string, unknown> = {}) {
  const log = await installM37(page, { ...gets(ctx), ...over }, backend(ctx));
  await page.goto(path);
  return log;
}

/** Same rule as console.spec.ts "named controls": every interactive control needs an accessible name. */
async function unnamedControls(page: Page): Promise<string[]> {
  return page.locator("button, a[href], select, input, textarea, [role=button]").evaluateAll((els) =>
    els
      .filter((el) => {
        const aria = el.getAttribute("aria-label");
        if (aria && aria.trim()) return false;
        const by = el.getAttribute("aria-labelledby");
        if (by && by.split(/\s+/).map((id) => document.getElementById(id)?.textContent ?? "").join(" ").trim()) return false;
        const input = el as HTMLInputElement;
        if (input.labels && input.labels.length && Array.from(input.labels).map((l) => l.textContent ?? "").join(" ").trim()) return false;
        return !(el.textContent ?? "").trim();
      })
      .map((el) => el.outerHTML.slice(0, 160)),
  );
}

test.describe("Lane D · taxonomy manager (Super Admin)", () => {
  test("tree, node detail with versions, create (slug from name) and retire with a reason", async ({ page }) => {
    const log = await open(page, "/platform/taxonomy", CTX_ADMIN);
    await expect(page.getByTestId("taxonomy-tree").getByTestId("taxonomy-row")).toHaveCount(6);
    await expect(page.getByTestId("taxonomy-count-niche")).toContainText("1");
    await page.getByTestId("taxonomy-row").filter({ hasText: "Baking" }).getByTestId("taxonomy-select").click();
    await expect(page.getByTestId("taxonomy-detail")).toContainText("Food & Drink › Baking");
    await expect(page.getByTestId("taxonomy-versions")).toContainText("Created");
    await page.getByTestId("taxonomy-new-industry").click();
    await page.getByTestId("taxonomy-create-name").fill("Home & Garden");
    await expect(page.getByTestId("taxonomy-create-slug")).toHaveValue("home-and-garden");
    await page.getByTestId("taxonomy-create-keywords").fill("Garden, DIY, garden");
    await page.getByTestId("taxonomy-create-submit").click();
    await expect.poll(() => posts(log.calls, "platform/taxonomy/nodes").length).toBe(1);
    const p = posts(log.calls, "platform/taxonomy/nodes")[0];
    expect(p.body).toEqual({ level: "industry", parent_id: null, slug: "home-and-garden", name: "Home & Garden", description: null, keywords: ["garden", "diy"], reason: null });
    expect(p.headers["idempotency-key"]).toBeTruthy();
    await page.getByTestId("taxonomy-row").filter({ hasText: "Baking" }).getByTestId("taxonomy-select").click();
    await page.getByTestId("taxonomy-retire").click();
    await page.getByTestId("taxonomy-status-dialog-reason").fill("merged into Bread");
    await page.getByTestId("taxonomy-status-dialog-submit").click();
    await expect.poll(() => posts(log.calls, `platform/taxonomy/nodes/${BAKING}/retire`).length).toBe(1);
    expect(posts(log.calls, `platform/taxonomy/nodes/${BAKING}/retire`)[0].body).toEqual({ expected_version: 1, reason: "merged into Bread" });
    expect(log.external).toEqual([]);
  });

  test("a client administrator is refused by the backend and sees the reason, not data", async ({ page }) => {
    const log = await open(page, "/platform/taxonomy", CTX_EDITOR);
    await expect(page.getByTestId("access-denied")).toContainText("PLATFORM_ADMIN_REQUIRED");
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });
});

test.describe("Lane D · client authorization matrix", () => {
  test("direct and inherited cells; authorizing a subtree for another client posts its node and reason", async ({ page }) => {
    const log = await open(page, "/platform/taxonomy/authorizations", CTX_ADMIN);
    const a = page.getByTestId("matrix-row").filter({ hasText: "Fixture Client A" });
    // Columns are sorted by path: Finance, Finance › Forex, Food & Drink, Food & Drink › Baking.
    await expect(a.getByTestId("matrix-cell").nth(2)).toHaveAttribute("data-state", "direct");
    await expect(a.getByTestId("matrix-cell").nth(0)).toHaveAttribute("data-state", "none");
    await expect(a.locator('[data-testid="matrix-cell"][data-state="inherited"]')).toHaveCount(1);
    const b = page.getByTestId("matrix-row").filter({ hasText: "Fixture Client B" });
    await expect(b.locator('[data-testid="matrix-cell"][data-state="none"]')).toHaveCount(4);
    await b.getByTestId("matrix-cell").nth(2).getByRole("button").click();
    await page.getByTestId("authz-dialog-reason").fill("pilot for baking brands");
    await page.getByTestId("authz-dialog-submit").click();
    await expect.poll(() => posts(log.calls, "platform/clients/fx-client-b/taxonomy").length).toBe(1);
    expect(posts(log.calls, "platform/clients/fx-client-b/taxonomy")[0].body).toEqual({ node_id: FOOD, reason: "pilot for baking brands" });
    await expect(page.getByTestId("access-done")).toContainText("Authorized Food & Drink for Fixture Client B");
  });
});

test.describe("Lane D · brand niches (client)", () => {
  test("a client admin adds a niche: one PUT with the full selection and the primary", async ({ page }) => {
    const log = await open(page, "/workspace/niches", CTX_EDITOR);
    await expect(page.getByTestId("niche-options").getByTestId("niche-option")).toHaveCount(4);
    await expect(page.getByTestId("niche-selected")).toContainText("Primary");
    await page.getByLabel(`Select ${N.sour.path_label}`).check();
    await page.getByTestId("niches-save").click();
    await expect.poll(() => posts(log.calls, `clients/${TEN}/brands/${BR}/niches`, "PUT").length).toBe(1);
    expect(posts(log.calls, `clients/${TEN}/brands/${BR}/niches`, "PUT")[0].body).toEqual({ node_ids: [BREAD, SOUR], primary_node_id: BREAD });
    await expect(page.getByTestId("niches-done")).toContainText("1 added, 0 removed");
  });

  test("a client viewer reads the selection but every control is disabled with its reason", async ({ page }) => {
    const log = await open(page, "/workspace/niches", CTX_VIEWER);
    await expect(page.getByTestId("niche-option").first().getByRole("checkbox")).toBeDisabled();
    await expect(page.getByTestId("niches-role-note")).toContainText("needs this role: Administrator");
    await expect(page.getByTestId("niches-save")).toBeDisabled();
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });
});

test.describe("Lane D · knowledge levels composer", () => {
  test("a client viewer composes the shared and client levels only; candidates of an unrequested level read 'not requested'", async ({ page }) => {
    const log = await open(page, "/intelligence/knowledge", CTX_VIEWER);
    await expect(page.getByTestId("level-card-brand")).toContainText("Internal");
    await expect(page.getByTestId("compose-level-brand")).toBeDisabled();
    await page.getByTestId("compose-query").fill("winter starter care");
    await page.getByTestId("compose-submit").click();
    await expect(page.getByTestId("compose-result")).toBeVisible();
    expect(posts(log.calls, "category-knowledge/compose")[0].body).toEqual({ tenant_id: TEN, brand_id: BR, query: "winter starter care", k: 8, levels: ["shared", "client"] });
    await expect(page.getByTestId("compose-candidates-brand")).toContainText("not requested");
    await expect(page.getByTestId("compose-item")).toHaveCount(1);
    await expect(page.getByTestId("compose-item")).toContainText("client_authorization:fx-authz-1");
    await expect(page.getByTestId("compose-result").getByTestId("search-mode")).toContainText("Search by words");
  });
});

test.describe("Lane D · why this topic", () => {
  for (const width of [1440, 390]) {
    test(`every value of the references stands inside its box at ${width}`, async ({ page }) => {
      const long = "Fixture handbook about risk management for people who open their first account";
      const why = { ...WHY, references: WHY.references.map((r) => ({ ...r, title: r.title && `${r.title}: ${long}`, source_label: long })) };
      await page.setViewportSize({ width, height: 900 });
      await open(page, `/intelligence/why?execution_id=${EXEC}`, CTX_EDITOR, { [`category-knowledge/executions/${EXEC}/why`]: why });
      await expect(page.getByTestId("why-ref")).toHaveCount(3);
      await expect(page.getByTestId("why-ref").first()).toContainText(long);
      expect(await page.locator(".table-wrap").evaluateAll((all) => all.flatMap((e) => {
        const right = e.getBoundingClientRect().right + 1;
        return [...e.querySelectorAll("tbody th, tbody td, tbody td > *")].filter((c) => c.getBoundingClientRect().right > right).map((c) => (c.textContent ?? "").slice(0, 40));
      }))).toEqual([]);
      await page.screenshot({ path: test.info().outputPath(`why-${width}.png`), fullPage: true });
    });
  }

  test("references by level with the deterministic rationale; shared text is withheld; a foreign id reads not found", async ({ page }) => {
    const log = await open(page, "/intelligence/why", CTX_EDITOR);
    await expect(page.getByTestId("why-run")).toHaveText(["Starter care in winter"]); // not the frame of an automation
    const asked = new URLSearchParams(log.calls.find((c) => c.path === "executions")?.search);
    expect(asked.get("brand_id")).toBe(BR);
    await page.getByTestId("why-run").first().click();
    const panel = page.getByTestId("why-panel");
    await expect(panel).toHaveAttribute("data-state", "OK");
    await expect(page.getByTestId("why-rationale")).toContainText("deterministic summary");
    await expect(page.getByTestId("why-selected")).toContainText("Starter care in winter");
    await expect(page.getByTestId("why-group")).toHaveCount(3);
    await expect(page.locator('[data-testid="why-group"][data-level="shared"]')).toContainText("Shared item · Food & Drink › Baking › Bread › Sourdough");
    const why = log.calls.find((c) => c.path === `category-knowledge/executions/${EXEC}/why`);
    expect(why?.search).toContain(`brand_id=${BR}`);
    expect(why?.search).toContain(`tenant_id=${TEN}`);
    await page.getByTestId("why-execution-input").fill("20000000-0000-4000-8000-000000000999");
    await page.getByTestId("why-execution-open").click();
    await expect(page.getByTestId("why-panel")).toHaveAttribute("data-state", "NOT_FOUND");
  });
});

test.describe("Lane D · brand scope", () => {
  for (const [path, area] of [["/workspace/niches", "niches"], ["/intelligence/knowledge", "knowledge"], ["/intelligence/why", "why"], ["/learning", "learning"]]) {
    test(`${path} never claims "no brand" while the client is still loading`, async ({ page }) => {
      await installM37(page, gets(CTX_APPROVER), backend(CTX_APPROVER));
      let release = () => {};
      const held = new Promise<void>((resolve) => (release = resolve));
      await page.route(`**/api/sandbox/clients/${TEN}`, async (route) => {
        await held;
        await route.fallback();
      });
      await page.goto(path);
      await expect(page.getByTestId(`${area}-scope-tenant`)).toHaveValue(TEN);
      await expect(page.getByTestId("loading-state").first()).toBeVisible();
      await expect(page.getByTestId(`${area}-no-brand`)).toHaveCount(0);
      release();
      await expect(page.getByTestId(`${area}-scope`)).toHaveText("Brand Fixture Brand A"); // one brand: nothing to choose
      await expect(page.getByTestId(`${area}-no-brand`)).toHaveCount(0);
    });
  }
});

test.describe("Lane D · Learning Center", () => {
  test("flags, evaluate / approve / rollback transitions and a new weighting proposal", async ({ page }) => {
    const log = await open(page, "/learning", CTX_APPROVER);
    await expect(page.getByTestId("learning-fine-tuning")).toContainText("OFF");
    await expect(page.getByTestId("learning-cross-client")).toContainText("OFF");
    await expect(page.getByTestId("learning-benchmark-evidence")).toHaveText("NO");
    await expect(page.getByTestId("learning-row")).toHaveCount(3);
    await page.locator('[data-testid="learning-row"][data-status="PROPOSED"]').getByTestId("learning-evaluate").click();
    await expect.poll(() => posts(log.calls, "learning/proposals/fx-lp-1/evaluate").length).toBe(1);
    expect(posts(log.calls, "learning/proposals/fx-lp-1/evaluate")[0].body).toEqual({ scope_level: "brand", tenant_id: TEN, brand_id: BR, reason: null });
    await expect(page.locator('[data-testid="learning-row"][data-status="EVALUATED"]').getByTestId("learning-approve")).toBeEnabled();
    await page.locator('[data-testid="learning-row"][data-status="ACTIVE"]').getByTestId("learning-rollback").click();
    await page.getByTestId("learning-dialog-reason").fill("regressed on the live brief");
    await page.getByTestId("learning-dialog-submit").click();
    await expect.poll(() => posts(log.calls, "learning/proposals/fx-lp-3/rollback").length).toBe(1);
    expect(posts(log.calls, "learning/proposals/fx-lp-3/rollback")[0].body).toEqual({ scope_level: "brand", tenant_id: TEN, brand_id: BR, reason: "regressed on the live brief" });
    await expect(page.getByTestId("learning-weight-relevance")).toHaveValue("0.7");
    await page.getByTestId("learning-weight-relevance").fill("0.8");
    await page.getByTestId("learning-rationale").fill("more weight on relevance");
    await page.getByTestId("learning-create-submit").click();
    await expect.poll(() => posts(log.calls, "learning/proposals").length).toBe(1);
    expect(posts(log.calls, "learning/proposals")[0].body).toEqual({
      scope_level: "brand", tenant_id: TEN, brand_id: BR, kind: "retrieval_weighting", target_key: "composer.weights",
      payload: { weights: { relevance: 0.8, freshness: 0.3, level_brand: 0.25, level_client: 0.2, level_shared: 0.05 } }, rationale: "more weight on relevance",
      corrects_proposal_id: null, // Lane H change control: an ordinary proposal corrects no HELD proposal
    });
    await expect(page.getByTestId("learning-corrects")).toHaveCount(0); // nothing is HELD
    expect(log.external).toEqual([]);
  });

  test("a proposal that corrects a HELD one carries that proposal's id", async ({ page }) => {
    const held = proposal("fx-lp-held", "HELD", { version: 4, change_control: { hold_codes: ["METRIC_REGRESSION"] } });
    const log = await open(page, "/learning", CTX_APPROVER, { "learning/proposals": { ...PROPOSALS, proposals: [...PROPOSALS.proposals, held] } });
    await page.getByTestId("learning-corrects").selectOption("fx-lp-held");
    await page.getByTestId("learning-rationale").fill("repairs the regression");
    await page.getByTestId("learning-create-submit").click();
    await expect.poll(() => posts(log.calls, "learning/proposals").length).toBe(1);
    expect(posts(log.calls, "learning/proposals")[0].body).toMatchObject({ kind: "retrieval_weighting", target_key: "composer.weights", corrects_proposal_id: "fx-lp-held" });
  });

  test("a client viewer is told the Learning Center is internal", async ({ page }) => {
    await open(page, "/learning", CTX_VIEWER);
    await expect(page.getByTestId("learning-internal")).toBeVisible();
  });
});

test.describe("Lane D · shared knowledge review (Super Admin)", () => {
  test("only a consented promotion can be approved; the review posts the decision and note; URL check refuses an IP literal", async ({ page }) => {
    const log = await open(page, "/platform/knowledge", CTX_ADMIN);
    await expect(page.locator('[data-testid="queue-row"][data-status="proposed"]').getByTestId("queue-approve")).toBeDisabled();
    await expect(page.locator('[data-testid="queue-row"][data-status="consented"]')).toContainText(TEN);
    await expect(page.locator('[data-testid="queue-row"][data-status="consented"]')).toContainText("1 email");
    await page.locator('[data-testid="queue-row"][data-status="consented"]').getByTestId("queue-approve").click();
    await page.getByTestId("shared-dialog-reason").fill("checked: anonymised and on-topic");
    await page.getByTestId("shared-dialog-submit").click();
    await expect.poll(() => posts(log.calls, `platform/clients/${TEN}/promotions/fx-promo-1/review`).length).toBe(1);
    expect(posts(log.calls, `platform/clients/${TEN}/promotions/fx-promo-1/review`)[0].body).toEqual({ decision: "approve", note: "checked: anonymised and on-topic" });
    await expect(page.getByTestId("shared-admin-done")).toContainText("fx-shared-9");
    await expect(page.locator('[data-testid="shared-item"][data-review="unreviewed"]').getByTestId("shared-approve")).toBeEnabled();
    await expect(page.getByTestId("sources-network")).toHaveText("OFF");
    await page.getByTestId("source-new").click();
    await page.getByTestId("source-url").fill("https://169.254.169.254/latest/meta-data");
    await page.getByTestId("source-url-check").click();
    await expect(page.getByTestId("source-url-result")).toHaveAttribute("data-allowed", "false");
    await expect(page.getByTestId("source-url-result")).toContainText("IP_LITERAL_REFUSED");
    await expect(page.getByTestId("source-url-result")).toContainText("Network calls made: 0");
    expect(posts(log.calls, "category-knowledge/url-check")[0].body).toEqual({ url: "https://169.254.169.254/latest/meta-data" });
    expect(log.external).toEqual([]);
  });
});

test.describe("Lane D · accessible names", () => {
  const PAGES: [string, { roles: string[] } & Record<string, unknown>, string][] = [
    ["/platform/taxonomy", CTX_ADMIN, "taxonomy-tree"],
    ["/platform/taxonomy/authorizations", CTX_ADMIN, "taxonomy-matrix"],
    ["/platform/knowledge", CTX_ADMIN, "queue-list"],
    ["/workspace/niches", CTX_EDITOR, "niche-options"],
    ["/intelligence/knowledge", CTX_EDITOR, "knowledge-levels"],
    ["/intelligence/why", CTX_EDITOR, "why-runs"],
    ["/learning", CTX_APPROVER, "learning-table"],
  ];
  for (const [path, ctx, ready] of PAGES) {
    test(`${path}: one h1 and every control is named`, async ({ page }) => {
      await open(page, path, ctx);
      await expect(page.getByTestId(ready)).toBeVisible();
      await expect(page.locator("h1")).toHaveCount(1);
      expect(await unnamedControls(page)).toEqual([]);
    });
  }
});
