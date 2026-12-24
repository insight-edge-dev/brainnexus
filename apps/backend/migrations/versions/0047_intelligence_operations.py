"""Mission 43 (operator OP-05, OP-06, OP-08, OP-10, OP-15; RC4 task T18; sandbox, pre-T00): intelligence operations.

Operator-approved enhancements beyond RC4, except the T18 records (canary, shadow comparison, drift alarms), which
implement the RC4 post-launch regression task in the sandbox. Additive:

* ``knowledge_sources``: more collectors (``youtube_channel`` over the network; ``document_upload``,
  ``licensed_import``, ``social_export``, ``client_knowledge`` as authorized imports) and source types, an optional
  competitor label, and the failure-recovery state (consecutive failures, next retry, last error).
* ``knowledge_collection_runs``: ``attempt`` and ``retry_of`` (a retry is a new run that names the failed one).
* ``shared_knowledge_items`` / ``client_intelligence_items``: enrichment (topics, entities, classification), the
  semantic duplicate link and the recorded human quarantine decision.
* ``knowledge_chunks``: chunk embeddings of an item. A chunk is visible exactly when its item is (policy subquery over
  the item table, whose own forced RLS and brand grants apply).
* ``knowledge_documents``: append-only provenance of uploaded / licensed files (hash, size, extractor; never bytes).
* ``content_requests``: a client's request for content; the trigger entry point of an automation.
* ``learning_shadow_runs`` (append-only), ``learning_canaries``, ``learning_canary_samples`` (append-only) and
  ``drift_alerts``: T18. ``auto_promote`` and ``counts_as_evidence`` are pinned false; a canary can only end in
  PASSED / FAILED / STOPPED, never in an activation.

Every new table: ENABLE + FORCE RLS, tenant predicate (brand predicate where the row has a brand); the application role
gets no DELETE and no TRUNCATE.

Downgrade: drops the new tables and columns (their rows are this revision's own data) and maps 0047-only collector and
source-type values onto 0043 values (``manual`` / ``manual_entry``, paused), so no source or knowledge item is lost.

Revision ID: 0047_intelligence_operations
Revises: 0046_media_rights_decisions
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0047_intelligence_operations"
down_revision = "0046_media_rights_decisions"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
BRAND_PRED = TENANT_PRED + " AND brand_id = current_setting('app.brand_id', true)"
PLATFORM_PRED = "current_setting('app.platform_admin', true) = 'on'"
NO_BRAND = "coalesce(current_setting('app.brand_id', true), '') = ''"

OLD_COLLECTORS = ("fixture", "manual", "rss", "website_fetch", "public_api")
NEW_COLLECTORS = ("youtube_channel", "document_upload", "licensed_import", "social_export", "client_knowledge")
OLD_TYPES = ("website", "rss_feed", "api", "dataset", "publication", "manual_entry", "fixture")
NEW_TYPES = ("youtube_channel", "competitor", "social", "licensed_data", "document", "client_knowledge")
IMPORT_COLLECTORS = ("fixture", "manual", "document_upload", "licensed_import", "social_export", "client_knowledge")
ITEM_TABLES = ("shared_knowledge_items", "client_intelligence_items")
TABLES = ("drift_alerts", "learning_canary_samples", "learning_canaries", "learning_shadow_runs", "content_requests",
          "knowledge_documents", "knowledge_chunks")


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


def _learning_policies(table: str, *, update: bool) -> None:
    """The same scope rule as ``learning_proposals`` (0043): a brand row in its brand, a shared row for the platform."""
    read = (f"((scope_level = 'brand' AND brand_id = current_setting('app.brand_id', true)) OR "
            f"(scope_level = 'shared' AND {NO_BRAND}))")
    write = (f"{TENANT_PRED} AND ((scope_level = 'brand' AND brand_id = current_setting('app.brand_id', true)) OR "
             f"(scope_level = 'shared' AND {NO_BRAND} AND {PLATFORM_PRED}))")
    op.execute(f"CREATE POLICY {table}_read ON {table} FOR SELECT USING ({TENANT_PRED} AND {read})")
    op.execute(f"CREATE POLICY {table}_insert ON {table} FOR INSERT WITH CHECK ({write})")
    if update:
        op.execute(f"CREATE POLICY {table}_update ON {table} FOR UPDATE USING ({write}) WITH CHECK ({write})")


SCOPE_COLS = """
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  scope_level text NOT NULL CHECK (scope_level IN ('brand', 'shared')),
  brand_id text NULL REFERENCES brands(brand_id),"""


def upgrade() -> None:
    # --- sources and runs ----------------------------------------------------------------------------------------
    op.execute("ALTER TABLE knowledge_sources DROP CONSTRAINT knowledge_sources_collector_check")
    op.execute(f"ALTER TABLE knowledge_sources ADD CONSTRAINT knowledge_sources_collector_check "
               f"CHECK (collector IN ({_in(OLD_COLLECTORS + NEW_COLLECTORS)}))")
    op.execute("ALTER TABLE knowledge_sources DROP CONSTRAINT knowledge_sources_source_type_check")
    op.execute(f"ALTER TABLE knowledge_sources ADD CONSTRAINT knowledge_sources_source_type_check "
               f"CHECK (source_type IN ({_in(OLD_TYPES + NEW_TYPES)}))")
    op.execute("ALTER TABLE knowledge_sources DROP CONSTRAINT knowledge_sources_real_terms_check")
    op.execute(f"""ALTER TABLE knowledge_sources ADD CONSTRAINT knowledge_sources_real_terms_check
      CHECK (collector IN ({_in(IMPORT_COLLECTORS)}) OR (
        url IS NOT NULL AND terms_url IS NOT NULL AND terms_reviewed_by IS NOT NULL AND terms_reviewed_at IS NOT NULL
        AND robots_policy IN ('allowed', 'not_applicable')))""")
    op.execute("""
ALTER TABLE knowledge_sources
  ADD COLUMN competitor_label text NULL
      CHECK (competitor_label IS NULL OR length(btrim(competitor_label)) BETWEEN 1 AND 120),
  ADD COLUMN consecutive_failures integer NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0),
  ADD COLUMN next_retry_at timestamptz NULL,
  ADD COLUMN last_error_code text NULL CHECK (last_error_code IS NULL OR length(last_error_code) <= 64),
  ADD CONSTRAINT knowledge_sources_licensed_check CHECK (collector <> 'licensed_import' OR permission_basis = 'licensed'),
  ADD CONSTRAINT knowledge_sources_client_knowledge_check CHECK (collector <> 'client_knowledge' OR level = 'client')""")
    op.execute("""
ALTER TABLE knowledge_collection_runs
  ADD COLUMN attempt integer NOT NULL DEFAULT 1 CHECK (attempt BETWEEN 1 AND 20),
  ADD COLUMN retry_of uuid NULL,
  ADD CONSTRAINT knowledge_collection_runs_retry_fkey FOREIGN KEY (retry_of, tenant_id)
      REFERENCES knowledge_collection_runs (run_id, tenant_id)""")

    # --- item enrichment -----------------------------------------------------------------------------------------
    for t in ITEM_TABLES:
        op.execute(f"""
ALTER TABLE {t}
  ADD COLUMN topics text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(topics) <= 24),
  ADD COLUMN entities jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(entities) = 'array'),
  ADD COLUMN classification jsonb NULL,
  ADD COLUMN enrichment_version text NULL,
  ADD COLUMN semantic_duplicate_of uuid NULL REFERENCES {t}(item_id),
  ADD COLUMN quarantine_decision text NULL CHECK (quarantine_decision IN ('confirmed', 'released')),
  ADD COLUMN quarantine_decided_by text NULL,
  ADD COLUMN quarantine_decided_at timestamptz NULL,
  ADD CONSTRAINT {t}_quarantine_review_check CHECK (
      (quarantine_decision IS NULL) = (quarantine_decided_by IS NULL)
      AND (quarantine_decided_by IS NULL) = (quarantine_decided_at IS NULL)
      AND (quarantine_decision IS DISTINCT FROM 'released' OR status <> 'quarantined')
      AND (quarantine_decided_by IS NULL OR quarantine_decided_by <> created_by)),
  ADD CONSTRAINT {t}_not_own_duplicate CHECK (semantic_duplicate_of IS DISTINCT FROM item_id)""")
        op.execute(f"CREATE INDEX idx_{t}_topics ON {t} USING gin (topics)")

    op.execute("""
CREATE TABLE knowledge_chunks (
  chunk_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  level text NOT NULL CHECK (level IN ('shared', 'client')),
  item_id uuid NOT NULL,
  seq integer NOT NULL CHECK (seq BETWEEN 0 AND 499),
  content text NOT NULL CHECK (length(content) BETWEEN 1 AND 2000),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
  embedding vector NOT NULL,
  space_id text NOT NULL,
  dim integer NOT NULL,
  embedding_synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (vector_dims(embedding) = dim),
  FOREIGN KEY (space_id, dim) REFERENCES memory_embedding_spaces (space_id, dim),
  UNIQUE (level, item_id, space_id, seq)
)""")
    _append_only("knowledge_chunks")
    _rls("knowledge_chunks")
    visible = ("((level = 'shared' AND EXISTS (SELECT 1 FROM shared_knowledge_items i WHERE"
               " i.item_id = knowledge_chunks.item_id AND i.tenant_id = knowledge_chunks.tenant_id)) OR"
               " (level = 'client' AND EXISTS (SELECT 1 FROM client_intelligence_items i WHERE"
               " i.item_id = knowledge_chunks.item_id AND i.tenant_id = knowledge_chunks.tenant_id)))")
    op.execute(f"CREATE POLICY knowledge_chunks_read ON knowledge_chunks FOR SELECT USING ({TENANT_PRED} AND {visible})")
    op.execute(f"CREATE POLICY knowledge_chunks_insert ON knowledge_chunks FOR INSERT "
               f"WITH CHECK ({TENANT_PRED} AND {NO_BRAND} AND (level = 'client' OR {PLATFORM_PRED}) AND {visible})")

    op.execute("""
CREATE TABLE knowledge_documents (
  document_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  level text NOT NULL CHECK (level IN ('shared', 'client')),
  source_id uuid NOT NULL,
  run_id uuid NOT NULL,
  filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 200),
  media_type text NOT NULL CHECK (length(media_type) BETWEEN 1 AND 120),
  byte_size integer NOT NULL CHECK (byte_size > 0),
  sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  extractor text NOT NULL CHECK (length(extractor) BETWEEN 1 AND 64),
  char_count integer NOT NULL CHECK (char_count >= 0),
  part_count integer NOT NULL CHECK (part_count >= 0),
  truncated boolean NOT NULL,
  uploaded_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (source_id, tenant_id) REFERENCES knowledge_sources (source_id, tenant_id),
  FOREIGN KEY (run_id, tenant_id) REFERENCES knowledge_collection_runs (run_id, tenant_id)
)""")
    op.execute("CREATE INDEX idx_knowledge_documents_source ON knowledge_documents (tenant_id, source_id, created_at DESC)")
    _append_only("knowledge_documents")
    _rls("knowledge_documents")
    op.execute(f"CREATE POLICY knowledge_documents_read ON knowledge_documents FOR SELECT "
               f"USING ({TENANT_PRED} AND {NO_BRAND})")
    op.execute(f"CREATE POLICY knowledge_documents_insert ON knowledge_documents FOR INSERT "
               f"WITH CHECK ({TENANT_PRED} AND {NO_BRAND} AND (level = 'client' OR {PLATFORM_PRED}))")

    # --- content requests (automation trigger entry point) ---------------------------------------------------------
    op.execute("""
CREATE TABLE content_requests (
  request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  topic text NOT NULL CHECK (length(btrim(topic)) BETWEEN 3 AND 200),
  content_format text NULL CHECK (content_format IS NULL OR length(content_format) <= 40),
  language text NULL CHECK (language IS NULL OR language ~ '^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$'),
  desired_date date NULL,
  notes jsonb NULL,
  automation_id uuid NULL REFERENCES automations(automation_id),
  status text NOT NULL DEFAULT 'SUBMITTED'
      CHECK (status IN ('SUBMITTED', 'ACCEPTED', 'DECLINED', 'CANCELLED')),
  run_id uuid NULL REFERENCES automation_runs(run_id),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 200),
  requested_by text NOT NULL,
  requested_at timestamptz NOT NULL DEFAULT now(),
  decided_by text NULL,
  decided_at timestamptz NULL,
  decision_reason text NULL CHECK (decision_reason IS NULL OR length(decision_reason) <= 500),
  CONSTRAINT content_requests_idem UNIQUE (tenant_id, brand_id, idempotency_key),
  CONSTRAINT content_requests_decided_check CHECK ((status = 'SUBMITTED') = (decided_at IS NULL)
      AND (decided_at IS NULL) = (decided_by IS NULL)),
  CONSTRAINT content_requests_run_check CHECK (run_id IS NULL OR (status = 'ACCEPTED' AND automation_id IS NOT NULL))
)""")
    op.execute("CREATE INDEX idx_content_requests_brand ON content_requests (tenant_id, brand_id, requested_at DESC)")
    op.execute("""
CREATE FUNCTION content_requests_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.brand_id <> OLD.brand_id OR NEW.topic <> OLD.topic
     OR NEW.notes IS DISTINCT FROM OLD.notes OR NEW.requested_by <> OLD.requested_by
     OR NEW.requested_at <> OLD.requested_at OR NEW.idempotency_key <> OLD.idempotency_key THEN
    RAISE EXCEPTION 'a content request is immutable once submitted' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.status IN ('DECLINED', 'CANCELLED') OR (OLD.status = 'ACCEPTED' AND NEW.status <> 'ACCEPTED')
     OR (OLD.run_id IS NOT NULL AND NEW.run_id IS DISTINCT FROM OLD.run_id) THEN
    RAISE EXCEPTION 'content request transition % -> % is not allowed', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$""")
    op.execute("CREATE TRIGGER content_requests_guard BEFORE UPDATE ON content_requests "
               "FOR EACH ROW EXECUTE FUNCTION content_requests_guard()")
    _brand_guard("content_requests")
    _rls("content_requests")
    scope = f"{TENANT_PRED} AND ({NO_BRAND} OR brand_id = current_setting('app.brand_id', true))"
    op.execute(f"CREATE POLICY content_requests_scope ON content_requests USING ({scope}) WITH CHECK ({scope})")

    # --- T18: shadow comparison, canary, drift alarms --------------------------------------------------------------
    op.execute(f"""
CREATE TABLE learning_shadow_runs (
  shadow_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),{SCOPE_COLS}
  proposal_id uuid NOT NULL REFERENCES learning_proposals(proposal_id),
  baseline_ref text NOT NULL,
  corpus_id text NOT NULL CHECK (length(corpus_id) BETWEEN 1 AND 100),
  corpus_sha256 text NOT NULL CHECK (corpus_sha256 ~ '^[0-9a-f]{{64}}$'),
  case_count integer NOT NULL CHECK (case_count >= 0),
  baseline_metrics jsonb NOT NULL,
  candidate_metrics jsonb NOT NULL,
  comparison jsonb NOT NULL,
  verdict text NOT NULL CHECK (verdict IN ('no_regression', 'regression', 'insufficient_data')),
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  counts_as_evidence boolean NOT NULL DEFAULT false CHECK (NOT counts_as_evidence),
  auto_promote boolean NOT NULL DEFAULT false CHECK (NOT auto_promote),
  CHECK ((scope_level = 'brand') = (brand_id IS NOT NULL))
)""")
    op.execute(f"""
CREATE TABLE learning_canaries (
  canary_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),{SCOPE_COLS}
  proposal_id uuid NOT NULL REFERENCES learning_proposals(proposal_id),
  baseline_ref text NOT NULL,
  percent integer NOT NULL CHECK (percent BETWEEN 1 AND 50),
  min_samples integer NOT NULL CHECK (min_samples BETWEEN 2 AND 1000),
  max_regression double precision NOT NULL CHECK (max_regression BETWEEN 0 AND 0.5),
  status text NOT NULL DEFAULT 'RUNNING' CHECK (status IN ('RUNNING', 'PASSED', 'FAILED', 'STOPPED')),
  verdict jsonb NULL,
  started_by text NOT NULL,
  started_at timestamptz NOT NULL DEFAULT now(),
  ended_by text NULL,
  ended_at timestamptz NULL,
  end_reason text NULL CHECK (end_reason IS NULL OR length(end_reason) <= 500),
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  auto_promote boolean NOT NULL DEFAULT false CHECK (NOT auto_promote),
  CHECK ((scope_level = 'brand') = (brand_id IS NOT NULL)),
  CHECK ((status = 'RUNNING') = (ended_at IS NULL))
)""")
    op.execute("CREATE UNIQUE INDEX learning_canaries_one_running ON learning_canaries "
               "(tenant_id, coalesce(brand_id, '')) WHERE status = 'RUNNING'")
    op.execute("""
CREATE FUNCTION learning_canaries_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status <> 'RUNNING' THEN
    RAISE EXCEPTION 'a % canary is final', OLD.status USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.brand_id IS DISTINCT FROM OLD.brand_id
     OR NEW.proposal_id <> OLD.proposal_id OR NEW.percent <> OLD.percent OR NEW.min_samples <> OLD.min_samples
     OR NEW.max_regression <> OLD.max_regression OR NEW.started_by <> OLD.started_by THEN
    RAISE EXCEPTION 'canary parameters are immutable' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$""")
    op.execute("CREATE TRIGGER learning_canaries_guard BEFORE UPDATE ON learning_canaries "
               "FOR EACH ROW EXECUTE FUNCTION learning_canaries_guard()")
    op.execute(f"""
CREATE TABLE learning_canary_samples (
  sample_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),{SCOPE_COLS}
  canary_id uuid NOT NULL REFERENCES learning_canaries(canary_id),
  arm text NOT NULL CHECK (arm IN ('baseline', 'canary')),
  unit_sha256 text NOT NULL CHECK (unit_sha256 ~ '^[0-9a-f]{{64}}$'),
  quality double precision NOT NULL,
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((scope_level = 'brand') = (brand_id IS NOT NULL)),
  UNIQUE (canary_id, unit_sha256)
)""")
    op.execute(f"""
CREATE TABLE drift_alerts (
  alert_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),{SCOPE_COLS}
  metric_key text NOT NULL CHECK (metric_key ~ '^[a-z][a-z0-9_.]{{1,63}}$'),
  method text NOT NULL CHECK (length(method) BETWEEN 1 AND 64),
  reference jsonb NOT NULL,
  current jsonb NOT NULL,
  statistic double precision NOT NULL,
  threshold double precision NOT NULL,
  severity text NOT NULL CHECK (severity IN ('warning', 'critical')),
  window_key text NOT NULL CHECK (length(window_key) BETWEEN 1 AND 100),
  status text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'ACKNOWLEDGED')),
  acknowledged_by text NULL,
  acknowledged_at timestamptz NULL,
  note text NULL CHECK (note IS NULL OR length(note) <= 500),
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  auto_action boolean NOT NULL DEFAULT false CHECK (NOT auto_action),
  CHECK ((scope_level = 'brand') = (brand_id IS NOT NULL)),
  CHECK ((status = 'ACKNOWLEDGED') = (acknowledged_by IS NOT NULL AND acknowledged_at IS NOT NULL)),
  CONSTRAINT drift_alerts_once UNIQUE NULLS NOT DISTINCT (tenant_id, brand_id, metric_key, window_key)
)""")
    for t in ("learning_shadow_runs", "learning_canaries", "learning_canary_samples", "drift_alerts"):
        _brand_guard(t)
        _rls(t)
        _learning_policies(t, update=t in ("learning_canaries", "drift_alerts"))
    for t in ("learning_shadow_runs", "learning_canary_samples"):
        _append_only(t)

    for t in ("content_requests", "learning_canaries", "drift_alerts"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {t} TO {APP_ROLE}")
    for t in ("knowledge_chunks", "knowledge_documents", "learning_shadow_runs", "learning_canary_samples"):
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {t}")
    op.execute("DROP FUNCTION IF EXISTS learning_canaries_guard()")
    op.execute("DROP FUNCTION IF EXISTS content_requests_guard()")
    for t in ITEM_TABLES:
        op.execute(f"DROP INDEX IF EXISTS idx_{t}_topics")
        op.execute(f"""
ALTER TABLE {t} DROP CONSTRAINT {t}_quarantine_review_check, DROP CONSTRAINT {t}_not_own_duplicate,
  DROP COLUMN topics, DROP COLUMN entities, DROP COLUMN classification, DROP COLUMN enrichment_version,
  DROP COLUMN semantic_duplicate_of, DROP COLUMN quarantine_decision, DROP COLUMN quarantine_decided_by,
  DROP COLUMN quarantine_decided_at""")
    op.execute("ALTER TABLE knowledge_collection_runs DROP CONSTRAINT knowledge_collection_runs_retry_fkey,"
               " DROP COLUMN attempt, DROP COLUMN retry_of")
    op.execute("ALTER TABLE knowledge_sources DROP CONSTRAINT knowledge_sources_licensed_check,"
               " DROP CONSTRAINT knowledge_sources_client_knowledge_check")
    # Forced RLS binds the owner: lift FORCE for this mapping only, inside this one transaction.
    op.execute("ALTER TABLE knowledge_sources NO FORCE ROW LEVEL SECURITY")
    op.execute(f"UPDATE knowledge_sources SET collector='manual', status=CASE WHEN status='active' THEN 'paused'"
               f" ELSE status END WHERE collector IN ({_in(NEW_COLLECTORS)})")
    op.execute(f"UPDATE knowledge_sources SET source_type='manual_entry' WHERE source_type IN ({_in(NEW_TYPES)})")
    op.execute("ALTER TABLE knowledge_sources FORCE ROW LEVEL SECURITY")
    for name, expr in (
            ("knowledge_sources_collector_check", f"collector IN ({_in(OLD_COLLECTORS)})"),
            ("knowledge_sources_source_type_check", f"source_type IN ({_in(OLD_TYPES)})"),
            ("knowledge_sources_real_terms_check", "collector IN ('fixture', 'manual') OR (url IS NOT NULL AND"
             " terms_url IS NOT NULL AND terms_reviewed_by IS NOT NULL AND terms_reviewed_at IS NOT NULL"
             " AND robots_policy IN ('allowed', 'not_applicable'))")):
        op.execute(f"ALTER TABLE knowledge_sources DROP CONSTRAINT {name}")
        op.execute(f"ALTER TABLE knowledge_sources ADD CONSTRAINT {name} CHECK ({expr})")
    op.execute("ALTER TABLE knowledge_sources DROP COLUMN competitor_label, DROP COLUMN consecutive_failures,"
               " DROP COLUMN next_retry_at, DROP COLUMN last_error_code")
