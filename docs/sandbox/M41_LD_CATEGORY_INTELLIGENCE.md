# Mission 41 Lane D: category intelligence (operator-approved beyond RC4; sandbox, pre-T00)

Status: **IMPLEMENTED + TESTED (sandbox, synthetic fixtures only)**, REVIEW_PENDING. These are operator-approved
enhancements (OP-05, OP-06, OP-08, OP-09, OP-15, OP-17; OP-03 as context; see
`docs/sandbox/PRODUCT_REQUIREMENTS_OPERATOR.md`), **not RC4 requirements**. Nothing here is live-validated: no real
provider or network call was made, nothing was collected from the internet, nothing was paid, uploaded or published.
Production HOLD and the T19/T47/T50/T51 gates still apply. An independent human reviewer has not signed off yet.

Branch `feat/M41-LD-category-intelligence` (worktree `bn-worktrees/m41-category`, based on `806b696`).

## 1. What it does

1. **Dynamic taxonomy (OP-05).** Industry → Category → Subcategory → Niche nodes (`core/taxonomy.py`), managed only by
   a human `platform_admin` in the operator tenant: create, rename, edit keywords, move, retire and restore. Nothing is
   deleted; every change is a new version (append-only history written by a trigger) with its actor and reason, plus a
   K01 audit event. Retiring a node with active children is refused. A synthetic sandbox seed
   (`core/data/taxonomy_seed_sandbox.json`, seed id `m41-ld-sandbox-v1`, 41 nodes: 6 industries, 7 categories,
   13 subcategories, 15 niches) is loaded
   only on request (`POST /platform/taxonomy/seed`, idempotent). Nothing is hard-coded to one industry.
2. **Client authorization and brand niches (OP-03, OP-05, OP-17).** A platform admin authorizes taxonomy subtrees per
   client (tenant); a client can never authorize itself (RLS write policy needs the platform claim). A client admin
   selects at most 12 nodes (one primary) per brand, each inside an active authorization; the policy's WITH CHECK
   re-checks the lineage in the database. Retired nodes and revoked authorizations make a selection "not usable"
   (reported, never silently hidden).
3. **Three knowledge levels and one composer (OP-08, OP-17).** `memory/category_knowledge.py`:
   * shared industry knowledge (operator tenant): only from a curated platform source with a permission basis, or a
     client promotion with the client admin's recorded consent **and** an independent platform reviewer (self-approval
     refused in code and by a CHECK; identifiers stripped before storage; the shared row never names the contributing
     client; `auto_apply` pinned false);
   * private client intelligence (tenant): a brand reads it only through an explicit, audited per-brand grant (all, or
     one node subtree; default none), enforced by the table's RLS policy;
   * brand memory: the existing `memory.intelligence.MemoryIntelligence` (unchanged, per brand).
   `KnowledgeComposer.compose` is deterministic and authorization-first: the brand's authorized node set, usable niches
   and grants are computed under its own RLS scope before any pgvector query; one score per item
   (`relevance·w_rel + freshness·w_fresh + w_level`, weights from the active Learning Center version or code defaults);
   instruction-like text is quarantined; every item carries provenance (level, node, source, permission basis, access
   basis, freshness, synthetic). Embeddings are the synthetic sandbox space `synthetic-hash-v1` (no provider call).
   Client viewers compose the shared and client levels only (brand memory stays internal).
4. **Acquisition engine (OP-06).** `sandbox/knowledge_acquisition.py` extends the Intelligence Hub collectors to
   taxonomy nodes: platform sources (shared level) and client sources (client level, node inside the client's
   authorization). Each source records its permission basis, terms URL / terms review / robots policy and rate limits
   (interval 5–43200 minutes, backfill 1–365 days). SSRF rules from the M38 egress module: https only, no userinfo,
   default port, no IP literals or numeric hosts, no local/internal/metadata names; resolution answers and each redirect
   hop are re-validated, through an injected resolver only. Collectors: `fixture` (deterministic synthetic entries from
   the node's names and keywords) and `manual` work; the real kinds `rss`, `website_fetch` and `public_api` ship
   **disabled** and refuse with `COLLECTOR_DISABLED` before any DNS lookup or socket. Historical backfill plus
   continuous collection through Temporal schedules (`workflows/knowledge_schedules.py`,
   `KnowledgeCollectionScheduleWorkflow`, activity `knowledge_collect_fire` on the core `-scheduler` queue). Collected
   items land unreviewed (context only) until an independent human review.
5. **Central Brain references and "why this topic" (OP-09).** `agents/central_brain/category_knowledge.py` adds the
   brand's category knowledge to W12/W09/W08 steps after brand memory (brand first) and records, per execution and
   step, every reference actually assembled, provided or cited (`knowledge_references`, append-only, composite FK to
   `brain_executions`). `GET /category-knowledge/executions/{id}/why` returns the references and a deterministic
   rationale (no model); RLS answers 404 outside the execution's own tenant and brand; shared titles are withheld (the
   content may come from another client) and client viewers do not see brand-memory titles.
6. **Learning Center (OP-15).** `memory/learning_center.py`: versioned proposals (`retrieval_weighting`,
   `prompt_template`, `strategy`), synthetic offline evaluation on benchmark `m41-ld-synthetic-v1`
   (`counts_as_evidence` pinned false), approval by a human who is not the proposer, activation (supersedes the
   previous version), rollback (restores the previous version, else the code defaults) and final rejection. Memory
   proposals (`reinforce_topic` / `avoid_topic`) can seed a strategy proposal. `fine_tuning` and `auto_apply` are pinned
   false; there is no cross-client learning (brand scope stays inside its tenant and brand; the shared scope is
   platform-only and evaluated on the synthetic benchmark). Only `retrieval_weighting` is consumed (by the composer).
7. **API, contracts and UI.** `sandbox/category_router.py` (49 paths under `/sandbox/v1`, typed Pydantic models,
   K01 audit on every change); `packages/contracts/openapi.json` and `apps/frontend/src/contracts/generated.ts`
   regenerated (additive only: 49 paths and 66 schemas added, none changed or removed). UI (self-contained,
   `apps/frontend/src/components/m41ld/`, client in `src/lib/category-intel.ts`, one delimited nav group
   "Category Intelligence" in `src/lib/nav.ts`):
   * Super Admin: `/platform/taxonomy` (taxonomy manager with version history), `/platform/taxonomy/authorizations`
     (client × industry/category matrix plus any-node authorization), `/platform/knowledge` (consented-promotion
     queue, shared items review, curated platform sources with a no-network URL check);
   * Client: `/workspace/niches` (brand niche selection), `/intelligence/knowledge` (three levels, composer preview,
     private intelligence and promotions, brand grants, shared knowledge, client sources), `/intelligence/why`
     ("why this topic" for the brand's executions), `/learning` (Learning Center).
   Missing values read "not reported" (never zero); synthetic records are labelled; Offline Demo Mode shows that the
   pages need Connected Sandbox Mode and makes no Lane D request.

## 2. Database: migration `0043_category_intelligence`

Numbered `0042_category_intelligence` (parent 0040) in the lane; renumbered at the central merge to
`0043_category_intelligence` with parent `0042_content_items` (Lane A), after `0041_cloudinary_media_store` (Lane B).

`down_revision = "0040_intelligence_collection"`. New tables only (no existing row is rewritten, so no data step and
no FORCE lift were needed): `taxonomy_nodes`, `taxonomy_node_versions`, `client_taxonomy_authorizations`,
`brand_niche_selections`, `brand_knowledge_grants`, `knowledge_sources`, `knowledge_collection_runs`,
`client_intelligence_items`, `knowledge_promotions`, `shared_knowledge_items`, `knowledge_references`,
`learning_proposals`. Every table: ENABLE + FORCE RLS, a `tenant_id` column and the tenant predicate on its policies
(29 policies); the application role gets SELECT/INSERT/UPDATE (versions and references: SELECT/INSERT) and never
DELETE or TRUNCATE. Functions: `m41ld_brand_of_tenant`, `taxonomy_nodes_guard`, `taxonomy_nodes_history`,
`taxonomy_lineage`, `m41ld_revocable_guard`, `knowledge_promotions_guard`, `learning_proposals_guard`. The composite FK from
`knowledge_references` uses UNIQUE `brain_executions_id_scope_key (execution_id, tenant_id, brand_id)`. The lane drafted
that constraint itself; after the central merge it is owned by `0042_content_items` (Lane A, identical definition), and
0043 only checks that it exists (fails closed otherwise). Reviewed RLS
exception: `taxonomy_nodes_read` lets every principal read the platform taxonomy (names and keywords only, never
client data); listed in `tests/test_b96_rls_catalog.py`.

## 3. API (all under `/sandbox/v1`)

* Taxonomy (platform admin): `GET|POST /platform/taxonomy/nodes`, `GET|PATCH /platform/taxonomy/nodes/{node_id}`,
  `POST …/{node_id}/move|retire|restore`, `POST /platform/taxonomy/seed`, `GET /platform/taxonomy/authorizations`,
  `POST /platform/clients/{tenant_id}/taxonomy`, `POST /platform/clients/{tenant_id}/taxonomy/{authorization_id}/revoke`.
* Client taxonomy and niches: `GET /clients/{tenant_id}/taxonomy`, `GET|PUT /clients/{tenant_id}/brands/{brand_id}/niches`.
* Grants: `GET|POST /clients/{tenant_id}/brands/{brand_id}/knowledge-grants`, `POST …/knowledge-grants/{grant_id}/revoke`.
* Private intelligence: `GET|POST /clients/{tenant_id}/client-intelligence`, `POST …/{item_id}/review|revoke`.
* Promotions: `GET|POST /clients/{tenant_id}/promotions`, `POST …/{promotion_id}/consent|withdraw`,
  `GET /platform/knowledge/promotions`, `POST /platform/clients/{tenant_id}/promotions/{promotion_id}/review`.
* Shared knowledge: `GET|POST /platform/knowledge/shared`, `POST …/shared/{item_id}/review|revoke`,
  `GET /clients/{tenant_id}/shared-knowledge`.
* Sources: `GET|POST /platform/knowledge/sources` and `GET|POST /clients/{tenant_id}/knowledge-sources`, each with
  `GET /{source_id}`, `POST /{source_id}/status|collect`, `GET /{source_id}/runs|schedule`.
* Composer and references: `POST /category-knowledge/compose`, `GET /category-knowledge/executions/{execution_id}/why`,
  `POST /category-knowledge/url-check` (static SSRF rules; never resolves or connects).
* Learning Center: `GET /learning/benchmark`, `GET|POST /learning/proposals`, `POST /learning/proposals/from-memory`,
  `GET /learning/proposals/{proposal_id}`, `POST …/{proposal_id}/evaluate|approve|activate|rollback|reject`.

## 4. Tests

Backend (`./dev.sh test backend …` on a throwaway Postgres with the lane's `BN_CI_PG_PORT`/`BN_CI_TEMPORAL_PORT`):
`test_m41ld_migration_0043.py`, `test_m41ld_taxonomy.py`, `test_m41ld_knowledge.py`, `test_m41ld_acquisition.py`
(includes a real Temporal schedule on the throwaway Temporal), `test_m41ld_brain_refs.py`, `test_m41ld_learning.py`,
support module `m41ld_support.py`. Negative coverage includes cross-tenant and cross-brand denial (API and RLS), a
client cannot manage the taxonomy, no client-level knowledge without a grant, promotion needs consent plus an
independent approver, SSRF refusals, real collectors disabled with zero network, references visible only in scope,
Learning promotion needs an independent approver, rollback restores, synthetic evaluation never counts as evidence.
Frontend: `e2e/m41-ld-units.spec.ts` (pure helpers), `e2e/m41-ld-offline.spec.ts` (offline pages),
`e2e/connected-m41-ld.spec.ts` (hermetic fixture backend: flows, request bodies, role gating, accessible names).
Fixture data is synthetic and is not evidence of backend behaviour. Results are recorded in the lane report.

## 5. Decisions and limitations (for L00 / the owner)

* The taxonomy read exception above (`taxonomy_nodes_read`) needs L00 review.
* Platform data (taxonomy, shared items, platform sources, shared learning) belongs to the operator tenant.
* A platform admin passes `require_client_admin` for client items and grants (same rule as the existing client admin
  checks) but never proposes or consents to a promotion. Compose and "why" are brand-scoped, so a platform admin gets
  `SCOPE_DENIED`; an oversight path is an open decision.
* ACTIVE `prompt_template` and `strategy` versions are recorded and readable, but no agent consumes them yet (prompts
  stay under prompt-registry governance).
* Collected items are context only until an independent human review; the knowledge-reference write also records
  brand-memory usage for existing brands (additive rows only).
* Real collectors stay disabled: enabling one needs a separate, explicit authorization, a real resolver/fetcher behind
  the same SSRF checks and the provider/egress gateways. Temporal schedule sync is opt-in in tests.
* The nav group may be relocated by the dual-dashboard lane; `WhyThisTopicPanel` is exported for embedding in the
  execution detail page (not done here: that file belongs to another lane).
* `PromotionQueue` rows carry an untyped `tenant_id` (and `consent_statement`); typing them is a contract change for L00.

## 6. Rollback

* Code: revert the lane commit (no other lane's file depends on it).
* Database: `alembic downgrade 0042_content_items` drops every Lane D table, function and policy (rows included; the
  data is Lane D's own) and keeps `brain_executions_id_scope_key` (owned by 0042). Run it only on a database that
  was migrated to `0043` and only with the owner's request and a fresh backup (`./dev.sh sandbox backup`); the
  persistent sandbox database was not migrated by this lane.
* Contracts: after a revert, regenerate (`apps/backend/scripts/export_openapi.py`, then `npm run gen:api`).
