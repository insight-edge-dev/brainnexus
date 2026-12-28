"""Mission 41 Lane D (operator-approved beyond RC4): category intelligence (2026-12-24; sandbox, pre-T00).

Operator requirements OP-05, OP-06, OP-08, OP-09, OP-15, OP-17 (``docs/sandbox/PRODUCT_REQUIREMENTS_OPERATOR.md``);
these are operator-approved enhancements, not RC4 requirements. New tables only (no existing row is rewritten):

* ``taxonomy_nodes``: the dynamic Industry -> Category -> Subcategory -> Niche catalogue. Platform data owned by the
  platform operator tenant: every client may READ it (reviewed exception in ``tests/test_b96_rls_catalog.py``: it holds
  names and keywords, never client data); only a platform-admin transaction in the operator tenant may INSERT or
  UPDATE it. Never deleted (DELETE/TRUNCATE refused by trigger, no grant): nodes are retired. A guard trigger keeps the
  level under the right parent level, keeps identity immutable, advances ``version`` by exactly one and refuses
  retiring a node that still has active children. ``taxonomy_node_versions`` (append-only) receives one row per
  insert/update from an AFTER trigger, so no change can skip the history.
* ``taxonomy_lineage(uuid)``: the node and its ancestors (STABLE SQL, invoker rights) used by the policies below.
* ``client_taxonomy_authorizations``: which subtrees a client (tenant) may use. Tenant predicate on every policy;
  writes additionally need the platform-admin claim (a client can never authorize itself).
* ``brand_niche_selections``: a brand's niches. Brand predicate; an active selection must lie inside an active
  authorization of the same tenant (checked in the policy's WITH CHECK through ``taxonomy_lineage``).
* ``brand_knowledge_grants``: explicit, audited per-brand grants to read client-level intelligence (default none).
  Written only in a tenant-wide transaction (no brand claim).
* ``knowledge_sources`` / ``knowledge_collection_runs``: taxonomy-aware acquisition sources with permission basis,
  terms/robots compliance metadata and rate limits (shared sources belong to the operator tenant and need the platform
  claim; client sources belong to their tenant). Real network collectors are refused by code (no request is made).
* ``shared_knowledge_items``: shared industry knowledge (operator tenant) from platform-curated sources or from an
  approved promotion; never stores the contributing client. Clients reach it only through the composer, which first
  computes the brand's authorized node set under the client's own RLS, then reads the operator tenant's items for those
  nodes (authorization first, pgvector ranking second).
* ``client_intelligence_items``: private client intelligence. Tenant predicate; a brand-scoped transaction sees an item
  only through an active grant for that brand (policy subquery); writes only tenant-wide.
* ``knowledge_promotions``: client item -> shared knowledge. Needs the client admin's recorded consent and an
  independent platform reviewer (CHECK: reviewer differs from the proposer and the consenting admin); approval and
  rejection need the platform claim; ``auto_apply`` is pinned false.
* ``knowledge_references``: per Central Brain execution, the knowledge actually used (level, node, source, score,
  step, purpose). Brand predicate, append-only, composite FK to ``brain_executions`` (adds the UNIQUE key
  ``brain_executions (execution_id, tenant_id, brand_id)``; ``execution_id`` is already the primary key).
* ``learning_proposals``: Learning Center versions (retrieval weighting, prompt-template text, strategy) with the
  status machine PROPOSED -> EVALUATED -> APPROVED -> ACTIVE (-> SUPERSEDED / ROLLED_BACK; REJECTED). The evaluation is
  pinned synthetic and never counts as evidence; the approver differs from the proposer; ``auto_apply`` and
  ``fine_tuning`` are pinned false. Brand-scope rows use the brand predicate; shared rows belong to the operator tenant
  and need the platform claim to write.

Every table has ENABLE + FORCE ROW LEVEL SECURITY, a ``tenant_id`` column and the tenant predicate on its policies
(the catalogue read policy of ``taxonomy_nodes`` is the one reviewed exception). The application role gets no DELETE
and no TRUNCATE on any of them.

Downgrade: drops everything this revision created (rows included: the data is lane D's own; nothing existed before).

Revision ID: 0043_category_intelligence
Revises: 0042_content_items
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0043_category_intelligence"
down_revision = "0042_content_items"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
BRAND_PRED = TENANT_PRED + " AND brand_id = current_setting('app.brand_id', true)"
PLATFORM_PRED = "current_setting('app.platform_admin', true) = 'on'"
NO_BRAND = "coalesce(current_setting('app.brand_id', true), '') = ''"

LEVELS = ("industry", "category", "subcategory", "niche")
PERMISSION_BASES = ("own_property", "public_api_terms", "licensed", "client_supplied", "open_license")
COLLECTORS = ("fixture", "manual", "rss", "website_fetch", "public_api")
SOURCE_TYPES = ("website", "rss_feed", "api", "dataset", "publication", "manual_entry", "fixture")
SCHEDULE_STATES = ("pending", "synced", "paused", "absent", "error", "sync_disabled")
LEARNING_STATUSES = ("PROPOSED", "EVALUATED", "APPROVED", "ACTIVE", "SUPERSEDED", "ROLLED_BACK", "REJECTED")
# drop order (dependents first)
TABLES = ("learning_proposals", "knowledge_references", "shared_knowledge_items", "knowledge_promotions",
          "client_intelligence_items", "knowledge_collection_runs", "knowledge_sources", "brand_knowledge_grants",
          "brand_niche_selections", "client_taxonomy_authorizations", "taxonomy_node_versions", "taxonomy_nodes")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")


def _append_only(table: str) -> None:
    op.execute(f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
               "FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
               "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")


def _brand_guard(table: str) -> None:
    op.execute(f"CREATE TRIGGER {table}_brand_of_tenant BEFORE INSERT OR UPDATE ON {table} "
               "FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant()")


def _embedding_columns() -> str:
    return """
      embedding vector NOT NULL,
      space_id text NOT NULL,
      dim integer NOT NULL,
      embedding_synthetic boolean NOT NULL,
      CHECK (vector_dims(embedding) = dim),
      FOREIGN KEY (space_id, dim) REFERENCES memory_embedding_spaces (space_id, dim)"""


def upgrade() -> None:
    # --- shared helpers -------------------------------------------------------------------------------------------
    op.execute("""
CREATE FUNCTION m41ld_brand_of_tenant() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.brand_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM brands b WHERE b.brand_id = NEW.brand_id AND b.tenant_id = NEW.tenant_id) THEN
    RAISE EXCEPTION 'brand % is not a brand of tenant %', NEW.brand_id, NEW.tenant_id
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  RETURN NEW;
END $$""")

    # --- taxonomy (platform catalogue, owned by the operator tenant) ----------------------------------------------
    op.execute(f"""
CREATE TABLE taxonomy_nodes (
  node_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  parent_id uuid NULL REFERENCES taxonomy_nodes(node_id),
  level text NOT NULL CHECK (level IN ({_in(LEVELS)})),
  slug text NOT NULL CHECK (slug ~ '^[a-z0-9][a-z0-9-]{{0,62}}$'),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
  description text NULL CHECK (description IS NULL OR length(description) <= 2000),
  keywords text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(keywords) <= 40),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'retired')),
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  sandbox_seed text NULL CHECK (sandbox_seed IS NULL OR sandbox_seed ~ '^[a-z0-9][a-z0-9.-]{{0,63}}$'),
  change_reason text NULL CHECK (change_reason IS NULL OR length(change_reason) <= 500),
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_by text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  retired_by text NULL,
  retired_at timestamptz NULL,
  CONSTRAINT taxonomy_nodes_root_check CHECK ((level = 'industry') = (parent_id IS NULL)),
  CONSTRAINT taxonomy_nodes_retired_check CHECK ((status = 'retired') = (retired_at IS NOT NULL AND retired_by IS NOT NULL)),
  CONSTRAINT taxonomy_nodes_sibling_slug_key UNIQUE NULLS NOT DISTINCT (parent_id, slug)
)""")
    op.execute("CREATE INDEX idx_taxonomy_nodes_parent ON taxonomy_nodes (parent_id)")
    op.execute("""
CREATE FUNCTION taxonomy_nodes_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  p record;
  want text;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF NEW.node_id <> OLD.node_id OR NEW.level <> OLD.level OR NEW.tenant_id <> OLD.tenant_id
       OR NEW.created_by <> OLD.created_by OR NEW.created_at <> OLD.created_at
       OR NEW.sandbox_seed IS DISTINCT FROM OLD.sandbox_seed THEN
      RAISE EXCEPTION 'taxonomy node identity is immutable' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.version <> OLD.version + 1 THEN
      RAISE EXCEPTION 'taxonomy node version must advance by exactly one' USING ERRCODE = 'check_violation';
    END IF;
  ELSIF NEW.version <> 1 THEN
    RAISE EXCEPTION 'a new taxonomy node starts at version 1' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.parent_id IS NOT NULL THEN
    SELECT level, status INTO p FROM taxonomy_nodes WHERE node_id = NEW.parent_id;
    want := CASE NEW.level WHEN 'category' THEN 'industry' WHEN 'subcategory' THEN 'category'
                           WHEN 'niche' THEN 'subcategory' END;
    IF p.level IS DISTINCT FROM want THEN
      RAISE EXCEPTION 'a % node must sit under a % node', NEW.level, want USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status = 'active' AND p.status <> 'active' THEN
      RAISE EXCEPTION 'an active node needs an active parent' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  IF NEW.status = 'retired' AND TG_OP = 'UPDATE' AND OLD.status = 'active' AND EXISTS (
      SELECT 1 FROM taxonomy_nodes c WHERE c.parent_id = NEW.node_id AND c.status = 'active') THEN
    RAISE EXCEPTION 'retire the active children of this node first' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$""")
    op.execute("CREATE TRIGGER taxonomy_nodes_guard BEFORE INSERT OR UPDATE ON taxonomy_nodes "
               "FOR EACH ROW EXECUTE FUNCTION taxonomy_nodes_guard()")
    op.execute("CREATE TRIGGER taxonomy_nodes_no_delete BEFORE DELETE ON taxonomy_nodes "
               "FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute("CREATE TRIGGER taxonomy_nodes_no_truncate BEFORE TRUNCATE ON taxonomy_nodes "
               "FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    _rls("taxonomy_nodes")
    # Reviewed exception (tests/test_b96_rls_catalog.py): the catalogue is readable by every client.
    op.execute("CREATE POLICY taxonomy_nodes_read ON taxonomy_nodes FOR SELECT USING (true)")
    op.execute(f"CREATE POLICY taxonomy_nodes_insert ON taxonomy_nodes FOR INSERT "
               f"WITH CHECK ({TENANT_PRED} AND {PLATFORM_PRED})")
    op.execute(f"CREATE POLICY taxonomy_nodes_update ON taxonomy_nodes FOR UPDATE "
               f"USING ({TENANT_PRED} AND {PLATFORM_PRED}) WITH CHECK ({TENANT_PRED} AND {PLATFORM_PRED})")

    op.execute(f"""
CREATE TABLE taxonomy_node_versions (
  version_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  node_id uuid NOT NULL REFERENCES taxonomy_nodes(node_id),
  version integer NOT NULL CHECK (version >= 1),
  action text NOT NULL CHECK (action IN ('create', 'rename', 'update', 'move', 'retire', 'restore')),
  parent_id uuid NULL,
  level text NOT NULL CHECK (level IN ({_in(LEVELS)})),
  slug text NOT NULL,
  name text NOT NULL,
  description text NULL,
  keywords text[] NOT NULL,
  status text NOT NULL,
  actor_id text NOT NULL,
  reason text NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (node_id, version)
)""")
    op.execute("""
CREATE FUNCTION taxonomy_nodes_history() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  act text;
BEGIN
  IF TG_OP = 'INSERT' THEN
    act := 'create';
  ELSIF NEW.status <> OLD.status THEN
    act := CASE WHEN NEW.status = 'retired' THEN 'retire' ELSE 'restore' END;
  ELSIF NEW.parent_id IS DISTINCT FROM OLD.parent_id THEN
    act := 'move';
  ELSIF NEW.name <> OLD.name OR NEW.slug <> OLD.slug THEN
    act := 'rename';
  ELSE
    act := 'update';
  END IF;
  INSERT INTO taxonomy_node_versions (tenant_id, node_id, version, action, parent_id, level, slug, name,
                                      description, keywords, status, actor_id, reason)
  VALUES (NEW.tenant_id, NEW.node_id, NEW.version, act, NEW.parent_id, NEW.level, NEW.slug, NEW.name,
          NEW.description, NEW.keywords, NEW.status, NEW.updated_by, NEW.change_reason);
  RETURN NULL;
END $$""")
    op.execute("CREATE TRIGGER taxonomy_nodes_history AFTER INSERT OR UPDATE ON taxonomy_nodes "
               "FOR EACH ROW EXECUTE FUNCTION taxonomy_nodes_history()")
    _append_only("taxonomy_node_versions")
    _rls("taxonomy_node_versions")
    op.execute(f"CREATE POLICY taxonomy_node_versions_read ON taxonomy_node_versions FOR SELECT USING ({TENANT_PRED})")
    op.execute(f"CREATE POLICY taxonomy_node_versions_insert ON taxonomy_node_versions FOR INSERT "
               f"WITH CHECK ({TENANT_PRED} AND {PLATFORM_PRED})")

    op.execute("""
CREATE FUNCTION taxonomy_lineage(p_node uuid) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = public AS $$
  WITH RECURSIVE up(node_id, parent_id, depth) AS (
    SELECT n.node_id, n.parent_id, 0 FROM taxonomy_nodes n WHERE n.node_id = p_node
    UNION ALL
    SELECT n.node_id, n.parent_id, up.depth + 1 FROM taxonomy_nodes n JOIN up ON n.node_id = up.parent_id
     WHERE up.depth < 8
  )
  SELECT coalesce(array_agg(up.node_id ORDER BY up.depth), '{}'::uuid[]) FROM up
$$""")

    # --- client authorization (platform admin) and brand niche selection (client admin) ----------------------------
    op.execute("""
CREATE TABLE client_taxonomy_authorizations (
  authorization_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  node_id uuid NOT NULL REFERENCES taxonomy_nodes(node_id),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
  granted_by text NOT NULL,
  granted_at timestamptz NOT NULL DEFAULT now(),
  reason text NULL CHECK (reason IS NULL OR length(reason) <= 500),
  revoked_by text NULL,
  revoked_at timestamptz NULL,
  revoke_reason text NULL CHECK (revoke_reason IS NULL OR length(revoke_reason) <= 500),
  CHECK ((status = 'revoked') = (revoked_at IS NOT NULL AND revoked_by IS NOT NULL))
)""")
    op.execute("CREATE UNIQUE INDEX client_taxonomy_authorizations_active ON client_taxonomy_authorizations "
               "(tenant_id, node_id) WHERE status = 'active'")
    op.execute("""
CREATE FUNCTION m41ld_revocable_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status <> 'active' THEN
    RAISE EXCEPTION '% row is final once %', TG_TABLE_NAME, OLD.status USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.node_id IS DISTINCT FROM OLD.node_id THEN
    RAISE EXCEPTION '% identity is immutable', TG_TABLE_NAME USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$""")
    op.execute("CREATE TRIGGER client_taxonomy_authorizations_guard BEFORE UPDATE ON client_taxonomy_authorizations "
               "FOR EACH ROW EXECUTE FUNCTION m41ld_revocable_guard()")
    _rls("client_taxonomy_authorizations")
    op.execute(f"CREATE POLICY client_taxonomy_authorizations_read ON client_taxonomy_authorizations FOR SELECT "
               f"USING ({TENANT_PRED})")
    op.execute(f"CREATE POLICY client_taxonomy_authorizations_insert ON client_taxonomy_authorizations FOR INSERT "
               f"WITH CHECK ({TENANT_PRED} AND {PLATFORM_PRED})")
    op.execute(f"CREATE POLICY client_taxonomy_authorizations_update ON client_taxonomy_authorizations FOR UPDATE "
               f"USING ({TENANT_PRED} AND {PLATFORM_PRED}) WITH CHECK ({TENANT_PRED} AND {PLATFORM_PRED})")

    op.execute("""
CREATE TABLE brand_niche_selections (
  selection_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  node_id uuid NOT NULL REFERENCES taxonomy_nodes(node_id),
  is_primary boolean NOT NULL DEFAULT false,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'removed')),
  selected_by text NOT NULL,
  selected_at timestamptz NOT NULL DEFAULT now(),
  removed_by text NULL,
  removed_at timestamptz NULL,
  CHECK ((status = 'removed') = (removed_at IS NOT NULL AND removed_by IS NOT NULL))
)""")
    op.execute("CREATE UNIQUE INDEX brand_niche_selections_active ON brand_niche_selections "
               "(tenant_id, brand_id, node_id) WHERE status = 'active'")
    op.execute("CREATE UNIQUE INDEX brand_niche_selections_primary ON brand_niche_selections "
               "(tenant_id, brand_id) WHERE status = 'active' AND is_primary")
    _brand_guard("brand_niche_selections")
    _rls("brand_niche_selections")
    inside = ("(brand_niche_selections.status <> 'active' OR EXISTS (SELECT 1 FROM client_taxonomy_authorizations a"
              " WHERE a.tenant_id = current_setting('app.tenant_id', true) AND a.status = 'active'"
              " AND a.node_id = ANY (taxonomy_lineage(brand_niche_selections.node_id))))")
    op.execute(f"CREATE POLICY brand_niche_selections_read ON brand_niche_selections FOR SELECT USING ({BRAND_PRED})")
    op.execute(f"CREATE POLICY brand_niche_selections_insert ON brand_niche_selections FOR INSERT "
               f"WITH CHECK ({BRAND_PRED} AND {inside})")
    op.execute(f"CREATE POLICY brand_niche_selections_update ON brand_niche_selections FOR UPDATE "
               f"USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED} AND {inside})")

    op.execute("""
CREATE TABLE brand_knowledge_grants (
  grant_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  node_id uuid NULL REFERENCES taxonomy_nodes(node_id),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
  granted_by text NOT NULL,
  granted_at timestamptz NOT NULL DEFAULT now(),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  revoked_by text NULL,
  revoked_at timestamptz NULL,
  revoke_reason text NULL CHECK (revoke_reason IS NULL OR length(revoke_reason) <= 500),
  CHECK ((status = 'revoked') = (revoked_at IS NOT NULL AND revoked_by IS NOT NULL))
)""")
    op.execute("CREATE UNIQUE INDEX brand_knowledge_grants_active ON brand_knowledge_grants "
               "(tenant_id, brand_id, coalesce(node_id, '00000000-0000-0000-0000-000000000000'::uuid)) "
               "WHERE status = 'active'")
    op.execute("CREATE TRIGGER brand_knowledge_grants_guard BEFORE UPDATE ON brand_knowledge_grants "
               "FOR EACH ROW EXECUTE FUNCTION m41ld_revocable_guard()")
    _brand_guard("brand_knowledge_grants")
    _rls("brand_knowledge_grants")
    op.execute(f"CREATE POLICY brand_knowledge_grants_read ON brand_knowledge_grants FOR SELECT "
               f"USING ({TENANT_PRED} AND ({NO_BRAND} OR brand_id = current_setting('app.brand_id', true)))")
    op.execute(f"CREATE POLICY brand_knowledge_grants_insert ON brand_knowledge_grants FOR INSERT "
               f"WITH CHECK ({TENANT_PRED} AND {NO_BRAND})")
    op.execute(f"CREATE POLICY brand_knowledge_grants_update ON brand_knowledge_grants FOR UPDATE "
               f"USING ({TENANT_PRED} AND {NO_BRAND}) WITH CHECK ({TENANT_PRED} AND {NO_BRAND})")

    # --- acquisition sources and runs ----------------------------------------------------------------------------
    op.execute(f"""
CREATE TABLE knowledge_sources (
  source_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  level text NOT NULL CHECK (level IN ('shared', 'client')),
  node_id uuid NOT NULL REFERENCES taxonomy_nodes(node_id),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
  source_type text NOT NULL CHECK (source_type IN ({_in(SOURCE_TYPES)})),
  url text NULL CHECK (url IS NULL OR length(url) <= 2048),
  collector text NOT NULL DEFAULT 'manual' CHECK (collector IN ({_in(COLLECTORS)})),
  permission_basis text NOT NULL CHECK (permission_basis IN ({_in(PERMISSION_BASES)})),
  terms_url text NULL CHECK (terms_url IS NULL OR length(terms_url) <= 2048),
  terms_reviewed_by text NULL,
  terms_reviewed_at timestamptz NULL,
  robots_policy text NOT NULL DEFAULT 'not_applicable'
      CHECK (robots_policy IN ('allowed', 'disallowed', 'not_applicable', 'unknown')),
  robots_checked_at timestamptz NULL,
  attribution_required boolean NOT NULL DEFAULT false,
  attribution_text text NULL CHECK (attribution_text IS NULL OR length(attribution_text) <= 300),
  compliance_notes text NULL CHECK (compliance_notes IS NULL OR length(compliance_notes) <= 2000),
  rate_limit_per_minute integer NOT NULL DEFAULT 6 CHECK (rate_limit_per_minute BETWEEN 1 AND 60),
  max_items_per_run integer NOT NULL DEFAULT 20 CHECK (max_items_per_run BETWEEN 1 AND 200),
  min_interval_minutes integer NOT NULL DEFAULT 60 CHECK (min_interval_minutes BETWEEN 1 AND 10080),
  fetch_interval_minutes integer NOT NULL DEFAULT 1440 CHECK (fetch_interval_minutes BETWEEN 5 AND 43200),
  sandbox_interval_seconds integer NULL CHECK (sandbox_interval_seconds IS NULL OR sandbox_interval_seconds IN (30, 60)),
  backfill_days integer NOT NULL DEFAULT 30 CHECK (backfill_days BETWEEN 1 AND 365),
  retention_days integer NOT NULL DEFAULT 365 CHECK (retention_days BETWEEN 1 AND 3650),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'revoked')),
  cursor jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  last_collected_at timestamptz NULL,
  last_run_at timestamptz NULL,
  schedule_state text NOT NULL DEFAULT 'pending' CHECK (schedule_state IN ({_in(SCHEDULE_STATES)})),
  schedule_error text NULL,
  schedule_synced_at timestamptz NULL,
  synthetic boolean NOT NULL,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT knowledge_sources_id_scope_key UNIQUE (source_id, tenant_id),
  CONSTRAINT knowledge_sources_synthetic_check CHECK (synthetic = (collector = 'fixture')),
  CONSTRAINT knowledge_sources_shared_basis_check CHECK (level <> 'shared' OR permission_basis <> 'client_supplied'),
  CONSTRAINT knowledge_sources_robots_check CHECK (status <> 'active' OR robots_policy <> 'disallowed'),
  CONSTRAINT knowledge_sources_real_terms_check CHECK (collector IN ('fixture', 'manual') OR (
      url IS NOT NULL AND terms_url IS NOT NULL AND terms_reviewed_by IS NOT NULL AND terms_reviewed_at IS NOT NULL
      AND robots_policy IN ('allowed', 'not_applicable')))
)""")
    op.execute("CREATE INDEX idx_knowledge_sources_node ON knowledge_sources (tenant_id, node_id)")
    _rls("knowledge_sources")
    op.execute(f"CREATE POLICY knowledge_sources_scope ON knowledge_sources USING ({TENANT_PRED}) "
               f"WITH CHECK ({TENANT_PRED} AND {NO_BRAND} AND (level = 'client' OR {PLATFORM_PRED}))")

    op.execute("""
CREATE TABLE knowledge_collection_runs (
  run_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  source_id uuid NOT NULL,
  level text NOT NULL CHECK (level IN ('shared', 'client')),
  mode text NOT NULL CHECK (mode IN ('backfill', 'incremental', 'manual')),
  trigger text NOT NULL CHECK (trigger IN ('schedule', 'manual', 'api')),
  collector text NOT NULL,
  status text NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
  window_start timestamptz NULL,
  window_end timestamptz NULL,
  cursor_before jsonb NULL,
  cursor_after jsonb NULL,
  new_count integer NOT NULL DEFAULT 0 CHECK (new_count >= 0),
  duplicate_count integer NOT NULL DEFAULT 0 CHECK (duplicate_count >= 0),
  rejected_count integer NOT NULL DEFAULT 0 CHECK (rejected_count >= 0),
  quarantined_count integer NOT NULL DEFAULT 0 CHECK (quarantined_count >= 0),
  error_code text NULL,
  idempotency_key text NULL CHECK (idempotency_key IS NULL OR length(idempotency_key) <= 200),
  temporal_workflow_id text NULL,
  actor_id text NOT NULL,
  detail jsonb NOT NULL DEFAULT '{}'::jsonb,
  synthetic boolean NOT NULL,
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz NULL,
  CONSTRAINT knowledge_collection_runs_id_scope_key UNIQUE (run_id, tenant_id),
  CONSTRAINT knowledge_collection_runs_source_fkey FOREIGN KEY (source_id, tenant_id)
      REFERENCES knowledge_sources (source_id, tenant_id)
)""")
    op.execute("CREATE UNIQUE INDEX knowledge_collection_runs_idem ON knowledge_collection_runs "
               "(tenant_id, source_id, idempotency_key) WHERE idempotency_key IS NOT NULL")
    op.execute("CREATE INDEX idx_knowledge_collection_runs_source ON knowledge_collection_runs "
               "(tenant_id, source_id, started_at DESC)")
    _rls("knowledge_collection_runs")
    op.execute(f"CREATE POLICY knowledge_collection_runs_scope ON knowledge_collection_runs USING ({TENANT_PRED}) "
               f"WITH CHECK ({TENANT_PRED} AND {NO_BRAND} AND (level = 'client' OR {PLATFORM_PRED}))")

    # --- knowledge levels ----------------------------------------------------------------------------------------
    op.execute(f"""
CREATE TABLE client_intelligence_items (
  item_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  node_id uuid NULL REFERENCES taxonomy_nodes(node_id),
  title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 300),
  content text NOT NULL CHECK (length(content) BETWEEN 1 AND 20000),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{{64}}$'),
  origin text NOT NULL CHECK (origin IN ('human', 'collected')),
  source_id uuid NULL,
  run_id uuid NULL,
  source_label text NOT NULL CHECK (length(source_label) BETWEEN 1 AND 200),
  permission_basis text NOT NULL CHECK (permission_basis IN ({_in(PERMISSION_BASES)})),
  external_ref text NULL CHECK (external_ref IS NULL OR length(external_ref) <= 500),
  published_at timestamptz NULL,
  collected_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NULL,
  review_state text NOT NULL DEFAULT 'unreviewed' CHECK (review_state IN ('unreviewed', 'approved', 'rejected')),
  reviewed_by text NULL,
  reviewed_at timestamptz NULL,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'quarantined', 'revoked')),
  quarantine_reason text NULL CHECK (quarantine_reason IS NULL OR length(quarantine_reason) <= 300),
  synthetic boolean NOT NULL,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),{_embedding_columns()},
  CONSTRAINT client_intelligence_items_collected_source_check CHECK ((origin = 'collected') = (source_id IS NOT NULL)),
  CONSTRAINT client_intelligence_items_review_check CHECK (
      (review_state = 'unreviewed') = (reviewed_by IS NULL) AND (reviewed_by IS NULL) = (reviewed_at IS NULL)),
  CONSTRAINT client_intelligence_items_independent_review CHECK (review_state <> 'approved' OR reviewed_by <> created_by),
  CONSTRAINT client_intelligence_items_source_fkey FOREIGN KEY (source_id, tenant_id)
      REFERENCES knowledge_sources (source_id, tenant_id),
  CONSTRAINT client_intelligence_items_dedup UNIQUE NULLS NOT DISTINCT (tenant_id, node_id, content_sha256)
)""")
    _rls("client_intelligence_items")
    granted = ("EXISTS (SELECT 1 FROM brand_knowledge_grants g WHERE g.tenant_id = client_intelligence_items.tenant_id"
               " AND g.brand_id = current_setting('app.brand_id', true) AND g.status = 'active'"
               " AND (g.node_id IS NULL OR (client_intelligence_items.node_id IS NOT NULL"
               " AND g.node_id = ANY (taxonomy_lineage(client_intelligence_items.node_id)))))")
    op.execute(f"CREATE POLICY client_intelligence_items_read ON client_intelligence_items FOR SELECT "
               f"USING ({TENANT_PRED} AND ({NO_BRAND} OR {granted}))")
    op.execute(f"CREATE POLICY client_intelligence_items_insert ON client_intelligence_items FOR INSERT "
               f"WITH CHECK ({TENANT_PRED} AND {NO_BRAND})")
    op.execute(f"CREATE POLICY client_intelligence_items_update ON client_intelligence_items FOR UPDATE "
               f"USING ({TENANT_PRED} AND {NO_BRAND}) WITH CHECK ({TENANT_PRED} AND {NO_BRAND})")

    op.execute("""
CREATE TABLE knowledge_promotions (
  promotion_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  client_item_id uuid NOT NULL REFERENCES client_intelligence_items(item_id),
  node_id uuid NOT NULL REFERENCES taxonomy_nodes(node_id),
  title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 300),
  content text NOT NULL CHECK (length(content) BETWEEN 1 AND 20000),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
  stripped jsonb NOT NULL DEFAULT '[]'::jsonb,
  status text NOT NULL DEFAULT 'proposed'
      CHECK (status IN ('proposed', 'consented', 'approved', 'rejected', 'withdrawn')),
  proposed_by text NOT NULL,
  proposed_by_user text NULL,
  proposed_at timestamptz NOT NULL DEFAULT now(),
  consent_by text NULL,
  consent_by_user text NULL,
  consent_at timestamptz NULL,
  consent_statement text NULL CHECK (consent_statement IS NULL OR length(consent_statement) BETWEEN 10 AND 500),
  reviewer_id text NULL,
  reviewer_user text NULL,
  reviewed_at timestamptz NULL,
  review_note text NULL CHECK (review_note IS NULL OR length(review_note) <= 1000),
  shared_item_id uuid NULL,
  auto_apply boolean NOT NULL DEFAULT false CHECK (NOT auto_apply),
  CONSTRAINT knowledge_promotions_consent_check CHECK (status NOT IN ('consented', 'approved') OR (
      consent_by IS NOT NULL AND consent_at IS NOT NULL AND consent_statement IS NOT NULL)),
  CONSTRAINT knowledge_promotions_review_check CHECK (status NOT IN ('approved', 'rejected') OR (
      reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL)),
  CONSTRAINT knowledge_promotions_independent_check CHECK (reviewer_id IS NULL OR (
      reviewer_id <> proposed_by AND reviewer_id IS DISTINCT FROM consent_by
      AND (reviewer_user IS NULL OR proposed_by_user IS NULL OR reviewer_user <> proposed_by_user)
      AND (reviewer_user IS NULL OR consent_by_user IS NULL OR reviewer_user <> consent_by_user))),
  CONSTRAINT knowledge_promotions_shared_item_check CHECK ((status = 'approved') = (shared_item_id IS NOT NULL))
)""")
    op.execute("CREATE UNIQUE INDEX knowledge_promotions_open ON knowledge_promotions (tenant_id, client_item_id) "
               "WHERE status IN ('proposed', 'consented', 'approved')")
    op.execute("""
CREATE FUNCTION knowledge_promotions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.client_item_id <> OLD.client_item_id OR NEW.node_id <> OLD.node_id
     OR NEW.title <> OLD.title OR NEW.content <> OLD.content OR NEW.content_sha256 <> OLD.content_sha256
     OR NEW.stripped <> OLD.stripped OR NEW.proposed_by <> OLD.proposed_by OR NEW.proposed_at <> OLD.proposed_at
     OR NEW.proposed_by_user IS DISTINCT FROM OLD.proposed_by_user THEN
    RAISE EXCEPTION 'a promotion''s content and origin are immutable' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status <> OLD.status AND NOT (
       (OLD.status = 'proposed' AND NEW.status IN ('consented', 'rejected', 'withdrawn'))
    OR (OLD.status = 'consented' AND NEW.status IN ('approved', 'rejected', 'withdrawn'))) THEN
    RAISE EXCEPTION 'promotion transition % -> % is not allowed', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = OLD.status AND OLD.status IN ('approved', 'rejected', 'withdrawn') THEN
    RAISE EXCEPTION 'a % promotion is final', OLD.status USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$""")
    op.execute("CREATE TRIGGER knowledge_promotions_guard BEFORE UPDATE ON knowledge_promotions "
               "FOR EACH ROW EXECUTE FUNCTION knowledge_promotions_guard()")
    _rls("knowledge_promotions")
    op.execute(f"CREATE POLICY knowledge_promotions_read ON knowledge_promotions FOR SELECT USING ({TENANT_PRED})")
    op.execute(f"CREATE POLICY knowledge_promotions_insert ON knowledge_promotions FOR INSERT "
               f"WITH CHECK ({TENANT_PRED} AND {NO_BRAND} AND status = 'proposed')")
    op.execute(f"CREATE POLICY knowledge_promotions_update ON knowledge_promotions FOR UPDATE "
               f"USING ({TENANT_PRED} AND {NO_BRAND}) WITH CHECK ({TENANT_PRED} AND {NO_BRAND} AND "
               f"(status IN ('proposed', 'consented', 'withdrawn') OR {PLATFORM_PRED}))")

    op.execute(f"""
CREATE TABLE shared_knowledge_items (
  item_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  node_id uuid NOT NULL REFERENCES taxonomy_nodes(node_id),
  title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 300),
  content text NOT NULL CHECK (length(content) BETWEEN 1 AND 20000),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{{64}}$'),
  source_kind text NOT NULL CHECK (source_kind IN ('curated_source', 'promotion')),
  source_id uuid NULL,
  run_id uuid NULL,
  promotion_id uuid NULL REFERENCES knowledge_promotions(promotion_id),
  source_label text NOT NULL CHECK (length(source_label) BETWEEN 1 AND 200),
  permission_basis text NOT NULL CHECK (permission_basis IN ({_in(PERMISSION_BASES)})),
  external_ref text NULL CHECK (external_ref IS NULL OR length(external_ref) <= 500),
  published_at timestamptz NULL,
  collected_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NULL,
  review_state text NOT NULL DEFAULT 'unreviewed' CHECK (review_state IN ('unreviewed', 'approved', 'rejected')),
  reviewed_by text NULL,
  reviewed_at timestamptz NULL,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'quarantined', 'revoked')),
  quarantine_reason text NULL CHECK (quarantine_reason IS NULL OR length(quarantine_reason) <= 300),
  synthetic boolean NOT NULL,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),{_embedding_columns()},
  CONSTRAINT shared_knowledge_items_kind_check CHECK (
      ((source_kind = 'curated_source') = (source_id IS NOT NULL))
      AND ((source_kind = 'promotion') = (promotion_id IS NOT NULL))),
  CONSTRAINT shared_knowledge_items_basis_check CHECK (permission_basis <> 'client_supplied' OR source_kind = 'promotion'),
  CONSTRAINT shared_knowledge_items_review_check CHECK (
      (review_state = 'unreviewed') = (reviewed_by IS NULL) AND (reviewed_by IS NULL) = (reviewed_at IS NULL)),
  CONSTRAINT shared_knowledge_items_independent_review CHECK (
      source_kind <> 'curated_source' OR review_state <> 'approved' OR reviewed_by <> created_by),
  CONSTRAINT shared_knowledge_items_promotion_reviewed CHECK (source_kind <> 'promotion' OR review_state = 'approved'),
  CONSTRAINT shared_knowledge_items_source_fkey FOREIGN KEY (source_id, tenant_id)
      REFERENCES knowledge_sources (source_id, tenant_id),
  CONSTRAINT shared_knowledge_items_dedup UNIQUE (tenant_id, node_id, content_sha256)
)""")
    op.execute("CREATE INDEX idx_shared_knowledge_items_node ON shared_knowledge_items (tenant_id, node_id, status)")
    _rls("shared_knowledge_items")
    op.execute(f"CREATE POLICY shared_knowledge_items_read ON shared_knowledge_items FOR SELECT USING ({TENANT_PRED})")
    op.execute(f"CREATE POLICY shared_knowledge_items_insert ON shared_knowledge_items FOR INSERT "
               f"WITH CHECK ({TENANT_PRED} AND {PLATFORM_PRED})")
    op.execute(f"CREATE POLICY shared_knowledge_items_update ON shared_knowledge_items FOR UPDATE "
               f"USING ({TENANT_PRED} AND {PLATFORM_PRED}) WITH CHECK ({TENANT_PRED} AND {PLATFORM_PRED})")

    # --- per-execution knowledge references (Central Brain) -------------------------------------------------------
    # Mission 41 central merge: brain_executions_id_scope_key (execution_id, tenant_id, brand_id) is created by
    # 0042_content_items (Lane A) with exactly this definition, and this lane drafted the same constraint. 0042 owns it
    # (it creates and drops it); 0043 only requires it for the knowledge_references composite FK and fails closed if
    # it is missing.
    op.execute("""
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'brain_executions_id_scope_key'
                 AND conrelid = 'brain_executions'::regclass AND contype = 'u') THEN
    RAISE EXCEPTION '0043_category_intelligence requires brain_executions_id_scope_key from 0042_content_items';
  END IF;
END $$;
""")
    op.execute("""
CREATE TABLE knowledge_references (
  reference_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  execution_id uuid NOT NULL,
  step_id text NOT NULL CHECK (length(step_id) BETWEEN 1 AND 64),
  role_id text NULL CHECK (role_id IS NULL OR length(role_id) <= 32),
  capability_id text NULL CHECK (capability_id IS NULL OR length(capability_id) <= 32),
  usage text NOT NULL CHECK (usage IN ('context', 'provided', 'cited')),
  purpose text NOT NULL CHECK (purpose ~ '^[a-z][a-z0-9_]{1,63}$'),
  level text NOT NULL CHECK (level IN ('shared', 'client', 'brand')),
  item_ref text NOT NULL CHECK (length(item_ref) BETWEEN 1 AND 200),
  item_id text NOT NULL CHECK (length(item_id) BETWEEN 1 AND 200),
  title text NULL CHECK (title IS NULL OR length(title) <= 300),
  node_id uuid NULL,
  node_path text NULL CHECK (node_path IS NULL OR length(node_path) <= 600),
  source_label text NULL CHECK (source_label IS NULL OR length(source_label) <= 200),
  source_kind text NULL CHECK (source_kind IS NULL OR length(source_kind) <= 64),
  permission_basis text NULL CHECK (permission_basis IS NULL OR length(permission_basis) <= 64),
  freshness text NULL CHECK (freshness IS NULL OR freshness IN ('fresh', 'aging', 'stale', 'unknown')),
  claim_support boolean NOT NULL,
  synthetic boolean NOT NULL,
  score double precision NULL,
  distance double precision NULL,
  query_sha256 text NULL CHECK (query_sha256 IS NULL OR query_sha256 ~ '^[0-9a-f]{64}$'),
  composer_version text NOT NULL CHECK (length(composer_version) BETWEEN 1 AND 64),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT knowledge_references_execution_fkey FOREIGN KEY (execution_id, tenant_id, brand_id)
      REFERENCES brain_executions (execution_id, tenant_id, brand_id),
  CONSTRAINT knowledge_references_once UNIQUE (execution_id, step_id, item_ref)
)""")
    op.execute("CREATE INDEX idx_knowledge_references_execution ON knowledge_references "
               "(tenant_id, brand_id, execution_id)")
    _append_only("knowledge_references")
    _brand_guard("knowledge_references")
    _rls("knowledge_references")
    op.execute(f"CREATE POLICY knowledge_references_brand ON knowledge_references USING ({BRAND_PRED}) "
               f"WITH CHECK ({BRAND_PRED})")

    # --- Learning Center ---------------------------------------------------------------------------------------------
    op.execute(f"""
CREATE TABLE learning_proposals (
  proposal_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  scope_level text NOT NULL CHECK (scope_level IN ('brand', 'shared')),
  brand_id text NULL REFERENCES brands(brand_id),
  node_id uuid NULL REFERENCES taxonomy_nodes(node_id),
  kind text NOT NULL CHECK (kind IN ('retrieval_weighting', 'prompt_template', 'strategy')),
  target_key text NOT NULL CHECK (target_key ~ '^[a-z][a-z0-9_.:-]{{1,99}}$'),
  version integer NOT NULL CHECK (version >= 1),
  payload jsonb NOT NULL,
  payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{{64}}$'),
  rationale text NOT NULL CHECK (length(btrim(rationale)) BETWEEN 3 AND 2000),
  status text NOT NULL DEFAULT 'PROPOSED' CHECK (status IN ({_in(LEARNING_STATUSES)})),
  proposed_by text NOT NULL,
  proposed_by_user text NULL,
  proposed_at timestamptz NOT NULL DEFAULT now(),
  evaluation jsonb NULL,
  evaluated_by text NULL,
  evaluated_at timestamptz NULL,
  evaluation_synthetic boolean NOT NULL DEFAULT true CHECK (evaluation_synthetic),
  counts_as_evidence boolean NOT NULL DEFAULT false CHECK (NOT counts_as_evidence),
  approved_by text NULL,
  approved_by_user text NULL,
  approved_at timestamptz NULL,
  activated_by text NULL,
  activated_at timestamptz NULL,
  previous_proposal_id uuid NULL REFERENCES learning_proposals(proposal_id),
  superseded_at timestamptz NULL,
  rolled_back_by text NULL,
  rolled_back_at timestamptz NULL,
  rollback_reason text NULL CHECK (rollback_reason IS NULL OR length(rollback_reason) <= 500),
  rejected_by text NULL,
  rejected_at timestamptz NULL,
  reject_reason text NULL CHECK (reject_reason IS NULL OR length(reject_reason) <= 500),
  source_memory_proposal_id uuid NULL,
  auto_apply boolean NOT NULL DEFAULT false CHECK (NOT auto_apply),
  fine_tuning boolean NOT NULL DEFAULT false CHECK (NOT fine_tuning),
  CONSTRAINT learning_proposals_scope_check CHECK ((scope_level = 'brand') = (brand_id IS NOT NULL)),
  CONSTRAINT learning_proposals_evaluated_check CHECK (
      status IN ('PROPOSED', 'REJECTED') OR (evaluation IS NOT NULL AND evaluated_at IS NOT NULL)),
  CONSTRAINT learning_proposals_approved_check CHECK (
      status NOT IN ('APPROVED', 'ACTIVE', 'SUPERSEDED', 'ROLLED_BACK') OR (approved_by IS NOT NULL AND approved_at IS NOT NULL)),
  CONSTRAINT learning_proposals_independent_check CHECK (approved_by IS NULL OR (approved_by <> proposed_by
      AND (approved_by_user IS NULL OR proposed_by_user IS NULL OR approved_by_user <> proposed_by_user))),
  CONSTRAINT learning_proposals_activated_check CHECK (
      status NOT IN ('ACTIVE', 'SUPERSEDED', 'ROLLED_BACK') OR activated_at IS NOT NULL),
  CONSTRAINT learning_proposals_version_key UNIQUE NULLS NOT DISTINCT (tenant_id, brand_id, kind, target_key, version)
)""")
    op.execute("CREATE UNIQUE INDEX learning_proposals_one_active ON learning_proposals "
               "(tenant_id, coalesce(brand_id, ''), kind, target_key) WHERE status = 'ACTIVE'")
    op.execute("""
CREATE FUNCTION learning_proposals_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.scope_level <> OLD.scope_level OR NEW.brand_id IS DISTINCT FROM OLD.brand_id
     OR NEW.node_id IS DISTINCT FROM OLD.node_id OR NEW.kind <> OLD.kind OR NEW.target_key <> OLD.target_key
     OR NEW.version <> OLD.version OR NEW.payload <> OLD.payload OR NEW.payload_sha256 <> OLD.payload_sha256
     OR NEW.proposed_by <> OLD.proposed_by OR NEW.proposed_at <> OLD.proposed_at
     OR NEW.proposed_by_user IS DISTINCT FROM OLD.proposed_by_user THEN
    RAISE EXCEPTION 'a learning proposal version is immutable' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status <> OLD.status AND NOT (
       (OLD.status = 'PROPOSED' AND NEW.status IN ('EVALUATED', 'REJECTED'))
    OR (OLD.status = 'EVALUATED' AND NEW.status IN ('APPROVED', 'REJECTED'))
    OR (OLD.status = 'APPROVED' AND NEW.status IN ('ACTIVE', 'REJECTED'))
    OR (OLD.status = 'ACTIVE' AND NEW.status IN ('SUPERSEDED', 'ROLLED_BACK'))
    OR (OLD.status = 'SUPERSEDED' AND NEW.status = 'ACTIVE')) THEN
    RAISE EXCEPTION 'learning proposal transition % -> % is not allowed', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = OLD.status AND OLD.status NOT IN ('EVALUATED') THEN
    RAISE EXCEPTION 'a % learning proposal cannot be changed in place', OLD.status USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$""")
    op.execute("CREATE TRIGGER learning_proposals_guard BEFORE UPDATE ON learning_proposals "
               "FOR EACH ROW EXECUTE FUNCTION learning_proposals_guard()")
    _brand_guard("learning_proposals")
    _rls("learning_proposals")
    scope = (f"((scope_level = 'brand' AND brand_id = current_setting('app.brand_id', true)) OR "
             f"(scope_level = 'shared' AND {NO_BRAND}))")
    op.execute(f"CREATE POLICY learning_proposals_read ON learning_proposals FOR SELECT "
               f"USING ({TENANT_PRED} AND {scope})")
    write = (f"{TENANT_PRED} AND ((scope_level = 'brand' AND brand_id = current_setting('app.brand_id', true)) OR "
             f"(scope_level = 'shared' AND {NO_BRAND} AND {PLATFORM_PRED}))")
    op.execute(f"CREATE POLICY learning_proposals_insert ON learning_proposals FOR INSERT WITH CHECK ({write})")
    op.execute(f"CREATE POLICY learning_proposals_update ON learning_proposals FOR UPDATE "
               f"USING ({write}) WITH CHECK ({write})")

    # --- grants: no DELETE, no TRUNCATE anywhere -------------------------------------------------------------------
    for t in ("taxonomy_nodes", "client_taxonomy_authorizations", "brand_niche_selections", "brand_knowledge_grants",
              "knowledge_sources", "knowledge_collection_runs", "client_intelligence_items", "knowledge_promotions",
              "shared_knowledge_items", "learning_proposals"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {t} TO {APP_ROLE}")
    for t in ("taxonomy_node_versions", "knowledge_references"):
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {t}")
    # brain_executions_id_scope_key belongs to 0042_content_items (dropped by its own downgrade), not to 0043
    for fn in ("learning_proposals_guard()", "knowledge_promotions_guard()", "m41ld_revocable_guard()",
               "taxonomy_lineage(uuid)", "taxonomy_nodes_history()", "taxonomy_nodes_guard()",
               "m41ld_brand_of_tenant()"):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}")
