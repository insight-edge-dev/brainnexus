"""Mission 48 (PROPOSED ADR-0089, extends ADR-0062 and ADR-0073): what is publicly known about a company, over years. Additive.

A company is a brand. Its approved facts are entries of ``client_intelligence_items`` (one searchable store, as before); these tables hold the
way there: what is asked for, which sources a person allowed, which part of the time was read, what a page said on which day.

``ci_profiles``, ``ci_profile_versions``  what the company wants to know, from which day on; every change is a new version (append-only).
``ci_sources``     every address that was found or named. Read only after another person approved it; then ``knowledge_source_id`` names its
    record in ``knowledge_sources`` (terms, right, permission for AI), which keeps deciding about its texts.
``ci_jobs``, ``ci_batches``  a history is read in parts: one source and one month (quarter, year) is one batch with its own state and lease.
``ci_documents``, ``ci_document_versions``  one page and each text it had, with five separate dates and how sure the day of publication is.
``ci_facts``       one statement with the exact words it rests on. It counts only when a person who did not add it approved it.
``ci_entities``, ``ci_relations``  who and what the approved facts are about.
``ci_gaps``        questions that no approved fact answers.
``ci_usage``       requests, bytes and money, for budgets and the page Costs.
``ci_waiting``, ``ci_due``  name waiting work of every client (ids only), a few per client in turn, so that a large history never stops the others.

Every table: ENABLE + FORCE RLS on client and brand; no DELETE and no TRUNCATE for the application role.

Downgrade: refused while a profile is recorded (nothing is deleted).

Revision ID: 0136_company_intelligence
Revises: 0135_release_roles
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0136_company_intelligence"
down_revision = "0135_release_roles"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWNER_ROLE = load_settings().db.owner_role
SCOPE = "(tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true))"
OLD_COLLECTORS = ("fixture", "manual", "rss", "website_fetch", "public_api", "youtube_channel", "document_upload", "licensed_import", "social_export",
                  "client_knowledge")
ENGINE = "company_research"
HEAD = """tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id)"""
CONFIDENCE = "('stated', 'derived', 'estimated', 'unknown')"

DDL = f"""
CREATE TABLE ci_profiles (
  profile_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  {HEAD},
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'archived')),
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  next_refresh_at timestamptz NULL,
  last_refresh_at timestamptz NULL,
  kept_at timestamptz NULL,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, brand_id)
);
CREATE TABLE ci_profile_versions (
  {HEAD},
  version integer NOT NULL CHECK (version >= 1),
  history_from date NOT NULL CHECK (history_from >= DATE '1900-01-01'),
  history_to date NULL CHECK (history_to >= history_from),
  part text NOT NULL CHECK (part IN ('month', 'quarter', 'year')),
  frequency text NOT NULL CHECK (frequency IN ('manual', 'six_hours', 'daily', 'weekly', 'monthly')),
  config jsonb NOT NULL CHECK (jsonb_typeof(config) = 'object'),
  changed text[] NOT NULL DEFAULT '{{}}',
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, brand_id, version)
);
CREATE TABLE ci_sources (
  source_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  {HEAD},
  url text NOT NULL CHECK (length(url) BETWEEN 9 AND 2048 AND url LIKE 'https://%'),
  url_key text NOT NULL CHECK (url_key ~ '^[0-9a-f]{{64}}$'),
  host text NOT NULL CHECK (length(host) BETWEEN 4 AND 253),
  kind text NOT NULL CHECK (kind IN ('website', 'feed', 'document', 'api', 'youtube_channel')),
  category text NOT NULL CHECK (category IN ('company', 'competitor', 'partner', 'regulator', 'industry', 'news', 'social')),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
  competitor text NULL CHECK (length(btrim(competitor)) BETWEEN 1 AND 120),
  found_by text NOT NULL CHECK (found_by IN ('person', 'profile', 'sitemap', 'page_link', 'feed_link', 'search')),
  found_at_url text NULL CHECK (length(found_at_url) <= 2048),
  evidence text NOT NULL CHECK (length(btrim(evidence)) BETWEEN 3 AND 500),
  relevance smallint NOT NULL DEFAULT 0 CHECK (relevance BETWEEN 0 AND 100),
  relevance_why text[] NOT NULL DEFAULT '{{}}',
  terms_url text NULL CHECK (length(terms_url) <= 2048),
  robots text NOT NULL DEFAULT 'unknown' CHECK (robots IN ('unknown', 'allowed', 'partly', 'disallowed', 'none', 'unavailable')),
  full_text boolean NOT NULL DEFAULT false,
  state text NOT NULL DEFAULT 'candidate' CHECK (state IN ('candidate', 'approved', 'refused', 'paused', 'revoked')),
  proposed_by text NOT NULL,
  proposed_at timestamptz NOT NULL DEFAULT now(),
  decided_by text NULL,
  decided_at timestamptz NULL,
  decision_note text NULL CHECK (length(decision_note) <= 1000),
  knowledge_source_id uuid NULL,
  max_pages integer NOT NULL DEFAULT 500 CHECK (max_pages BETWEEN 1 AND 100000),
  min_delay_ms integer NOT NULL DEFAULT 1000 CHECK (min_delay_ms BETWEEN 0 AND 60000),
  failures integer NOT NULL DEFAULT 0 CHECK (failures >= 0),
  open_again_at timestamptz NULL,
  last_error text NULL CHECK (length(last_error) <= 64),
  last_read_at timestamptz NULL,
  listed_all boolean NOT NULL DEFAULT false,
  validators jsonb NOT NULL DEFAULT '{{}}',
  synthetic boolean NOT NULL DEFAULT false,
  UNIQUE (tenant_id, brand_id, url_key),
  UNIQUE (source_id, tenant_id, brand_id),
  FOREIGN KEY (knowledge_source_id, tenant_id) REFERENCES knowledge_sources (source_id, tenant_id),
  CONSTRAINT ci_sources_second_person CHECK (state NOT IN ('approved', 'paused') OR (decided_by IS NOT NULL AND decided_by <> proposed_by)),
  CONSTRAINT ci_sources_right CHECK (state NOT IN ('approved', 'paused') OR (knowledge_source_id IS NOT NULL AND terms_url IS NOT NULL AND robots <> 'disallowed')),
  CONSTRAINT ci_sources_competitor CHECK ((category = 'competitor') = (competitor IS NOT NULL))
);
CREATE TABLE ci_jobs (
  job_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  {HEAD},
  kind text NOT NULL CHECK (kind IN ('history', 'refresh', 'discovery', 'reread')),
  state text NOT NULL DEFAULT 'running' CHECK (state IN ('running', 'paused', 'budget', 'cancelled', 'done', 'failed')),
  profile_version integer NOT NULL,
  started_how text NOT NULL CHECK (started_how IN ('person', 'schedule')),
  window_start timestamptz NOT NULL,
  window_end timestamptz NOT NULL CHECK (window_end > window_start),
  max_pages integer NOT NULL CHECK (max_pages BETWEEN 1 AND 1000000),
  idempotency_key text NULL CHECK (length(idempotency_key) BETWEEN 8 AND 200),
  reason text NULL CHECK (length(reason) <= 300),
  created_by text NOT NULL,
  changed_by text NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz NULL,
  UNIQUE (job_id, tenant_id, brand_id),
  UNIQUE (tenant_id, brand_id, idempotency_key),
  CHECK ((finished_at IS NOT NULL) = (state IN ('cancelled', 'done', 'failed')))
);
CREATE UNIQUE INDEX ci_jobs_one_open ON ci_jobs (tenant_id, brand_id, kind) WHERE finished_at IS NULL;
CREATE TABLE ci_batches (
  batch_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  {HEAD},
  job_id uuid NOT NULL,
  source_id uuid NOT NULL,
  step text NOT NULL CHECK (step IN ('list', 'read', 'undated', 'recheck')),
  window_start timestamptz NOT NULL,
  window_end timestamptz NOT NULL CHECK (window_end > window_start),
  state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'running', 'done', 'failed', 'cancelled')),
  lease_until timestamptz NULL,
  worker text NULL,
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  next_try_at timestamptz NULL,
  counts jsonb NOT NULL DEFAULT '{{}}',
  error_code text NULL CHECK (length(error_code) <= 64),
  error text NULL CHECK (length(error) <= 300),
  started_at timestamptz NULL,
  finished_at timestamptz NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (job_id, tenant_id, brand_id) REFERENCES ci_jobs (job_id, tenant_id, brand_id),
  FOREIGN KEY (source_id, tenant_id, brand_id) REFERENCES ci_sources (source_id, tenant_id, brand_id),
  UNIQUE (job_id, source_id, step, window_start),
  CHECK ((state = 'running') = (lease_until IS NOT NULL))
);
CREATE INDEX ci_batches_open ON ci_batches (tenant_id, brand_id, created_at) WHERE state IN ('waiting', 'running');
CREATE TABLE ci_documents (
  document_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  {HEAD},
  source_id uuid NOT NULL,
  url text NOT NULL CHECK (length(url) <= 2048),
  url_key text NOT NULL CHECK (url_key ~ '^[0-9a-f]{{64}}$'),
  state text NOT NULL DEFAULT 'found' CHECK (state IN ('found', 'read', 'outside', 'skipped', 'gone', 'failed', 'deleted')),
  state_why text NULL CHECK (length(state_why) <= 64),
  title text NULL CHECK (length(title) <= 300),
  version integer NOT NULL DEFAULT 0 CHECK (version >= 0),
  published_at timestamptz NULL,
  published_confidence text NOT NULL DEFAULT 'unknown' CHECK (published_confidence IN {CONFIDENCE}),
  published_how text NULL CHECK (length(published_how) <= 60),
  hint_at timestamptz NULL,
  modified_at timestamptz NULL,
  discovered_at timestamptz NOT NULL DEFAULT now(),
  collected_at timestamptz NULL,
  checked_at timestamptz NULL,
  etag text NULL CHECK (length(etag) <= 300),
  last_modified text NULL CHECK (length(last_modified) <= 100),
  same_as uuid NULL REFERENCES ci_documents(document_id),
  entry_text text NULL CHECK (length(entry_text) <= 20000),
  FOREIGN KEY (source_id, tenant_id, brand_id) REFERENCES ci_sources (source_id, tenant_id, brand_id),
  UNIQUE (tenant_id, brand_id, url_key),
  UNIQUE (document_id, tenant_id, brand_id),
  CHECK ((published_at IS NULL) = (published_confidence = 'unknown'))
);
CREATE INDEX ci_documents_open ON ci_documents (tenant_id, brand_id, source_id, state, hint_at);
CREATE INDEX ci_documents_day ON ci_documents (tenant_id, brand_id, published_at);
CREATE TABLE ci_document_versions (
  {HEAD},
  document_id uuid NOT NULL,
  version integer NOT NULL CHECK (version >= 1),
  text text NOT NULL CHECK (length(text) <= 1500000),
  text_sha256 text NOT NULL CHECK (text_sha256 ~ '^[0-9a-f]{{64}}$'),
  fingerprint text NOT NULL CHECK (fingerprint ~ '^[0-9a-f]{{16}}$'),
  media text NOT NULL CHECK (length(media) <= 120),
  bytes integer NOT NULL CHECK (bytes >= 0),
  language text NOT NULL CHECK (length(language) <= 20),
  reader text NOT NULL CHECK (length(reader) <= 40),
  truncated boolean NOT NULL DEFAULT false,
  extracted text NOT NULL DEFAULT 'waiting' CHECK (extracted IN ('waiting', 'done', 'held', 'failed', 'none')),
  extracted_by text NULL CHECK (length(extracted_by) <= 120),
  extracted_why text NULL CHECK (length(extracted_why) <= 300),
  flags text[] NOT NULL DEFAULT '{{}}',
  synthetic boolean NOT NULL DEFAULT false,
  collected_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (document_id, version),
  FOREIGN KEY (document_id, tenant_id, brand_id) REFERENCES ci_documents (document_id, tenant_id, brand_id)
);
CREATE INDEX ci_document_versions_same ON ci_document_versions (tenant_id, brand_id, text_sha256);
CREATE TABLE ci_facts (
  fact_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  {HEAD},
  document_id uuid NOT NULL,
  document_version integer NOT NULL,
  source_id uuid NOT NULL,
  kind text NOT NULL CHECK (kind IN ('launch', 'funding', 'acquisition', 'leadership', 'partnership', 'pricing', 'regulation', 'result', 'event', 'figure', 'statement')),
  statement text NOT NULL CHECK (length(btrim(statement)) BETWEEN 10 AND 1000),
  quote text NOT NULL CHECK (length(quote) BETWEEN 10 AND 2000),
  quote_start integer NOT NULL CHECK (quote_start >= 0),
  fact_key text NOT NULL CHECK (fact_key ~ '^[0-9a-f]{{64}}$'),
  event_from date NULL,
  event_to date NULL CHECK (event_to >= event_from),
  event_confidence text NOT NULL DEFAULT 'unknown' CHECK (event_confidence IN {CONFIDENCE}),
  subject text NULL CHECK (length(subject) <= 120),
  topics text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(topics) <= 24),
  entities jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(entities) = 'array'),
  relations jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(relations) = 'array'),
  figures jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(figures) = 'array'),
  confidence smallint NOT NULL CHECK (confidence BETWEEN 0 AND 100),
  extracted_by text NOT NULL CHECK (length(extracted_by) <= 120),
  also_in uuid[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(also_in) <= 200),
  state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'approved', 'refused', 'revoked', 'held')),
  held_why text NULL CHECK (length(held_why) <= 200),
  stale_since timestamptz NULL,
  stale_why text NULL CHECK (length(stale_why) <= 200),
  good_until timestamptz NULL,
  proposed_by text NOT NULL,
  decided_by text NULL,
  decided_at timestamptz NULL,
  decision_note text NULL CHECK (length(decision_note) <= 1000),
  item_id uuid NULL REFERENCES client_intelligence_items(item_id),
  synthetic boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (document_id, document_version) REFERENCES ci_document_versions (document_id, version),
  FOREIGN KEY (source_id, tenant_id, brand_id) REFERENCES ci_sources (source_id, tenant_id, brand_id),
  UNIQUE (tenant_id, brand_id, document_id, fact_key),
  UNIQUE (fact_id, tenant_id, brand_id),
  CONSTRAINT ci_facts_second_person CHECK (state <> 'approved' OR (decided_by IS NOT NULL AND decided_by <> proposed_by)),
  CONSTRAINT ci_facts_event CHECK ((event_from IS NULL) = (event_confidence = 'unknown'))
);
CREATE INDEX ci_facts_state ON ci_facts (tenant_id, brand_id, state, created_at DESC);
CREATE INDEX ci_facts_words ON ci_facts (tenant_id, brand_id, fact_key);
CREATE INDEX ci_facts_time ON ci_facts (tenant_id, brand_id, event_from);
CREATE TABLE ci_entities (
  entity_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  {HEAD},
  kind text NOT NULL CHECK (kind IN ('company', 'person', 'product', 'place', 'authority', 'other')),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 160),
  name_key text NOT NULL,
  first_seen date NULL,
  last_seen date NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, brand_id, name_key)
);
CREATE TABLE ci_relations (
  relation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  {HEAD},
  fact_id uuid NOT NULL,
  subject_id uuid NOT NULL REFERENCES ci_entities(entity_id),
  relation text NOT NULL CHECK (length(relation) BETWEEN 2 AND 60),
  object_id uuid NOT NULL REFERENCES ci_entities(entity_id),
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (fact_id, tenant_id, brand_id) REFERENCES ci_facts (fact_id, tenant_id, brand_id),
  UNIQUE (fact_id, subject_id, relation, object_id)
);
CREATE TABLE ci_gaps (
  gap_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  {HEAD},
  question text NOT NULL CHECK (length(btrim(question)) BETWEEN 3 AND 500),
  question_key text NOT NULL,
  why text NOT NULL CHECK (length(why) <= 300),
  times integer NOT NULL DEFAULT 1 CHECK (times >= 1),
  state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'answered', 'dismissed')),
  created_by text NOT NULL,
  closed_by text NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, brand_id, question_key)
);
CREATE TABLE ci_model_orders (
  order_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  {HEAD},
  state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'running', 'done', 'held', 'cancelled')),
  document_ids uuid[] NOT NULL CHECK (cardinality(document_ids) BETWEEN 1 AND 50),
  done_ids uuid[] NOT NULL DEFAULT '{{}}',
  max_microcredits bigint NOT NULL CHECK (max_microcredits >= 0),
  spent_microcredits bigint NOT NULL DEFAULT 0 CHECK (spent_microcredits >= 0),
  statements integer NOT NULL DEFAULT 0 CHECK (statements >= 0),
  real boolean NOT NULL,
  execution_id uuid NULL,
  why text NULL CHECK (length(why) <= 400),
  lease_until timestamptz NULL,
  attempts integer NOT NULL DEFAULT 0,
  idempotency_key text NULL CHECK (length(idempotency_key) BETWEEN 8 AND 200),
  ordered_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz NULL,
  UNIQUE (tenant_id, brand_id, idempotency_key),
  CHECK ((finished_at IS NOT NULL) = (state IN ('done', 'held', 'cancelled'))),
  CHECK (NOT real OR (execution_id IS NOT NULL AND max_microcredits > 0))
);
CREATE UNIQUE INDEX ci_model_orders_one_open ON ci_model_orders (tenant_id, brand_id) WHERE finished_at IS NULL;
CREATE TABLE ci_usage (
  seq bigserial PRIMARY KEY,
  {HEAD},
  job_id uuid NULL,
  source_id uuid NULL,
  kind text NOT NULL CHECK (kind IN ('page', 'search', 'extraction', 'meaning')),
  requests integer NOT NULL DEFAULT 0 CHECK (requests >= 0),
  bytes bigint NOT NULL DEFAULT 0 CHECK (bytes >= 0),
  microcredits bigint NOT NULL DEFAULT 0 CHECK (microcredits >= 0),
  at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ci_usage_month ON ci_usage (tenant_id, brand_id, at);

CREATE FUNCTION ci_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END $$;
CREATE TRIGGER ci_profile_versions_kept BEFORE UPDATE OR DELETE ON ci_profile_versions FOR EACH ROW EXECUTE FUNCTION ci_append_only();

-- the words of a version may only be taken out (retention, deletion), never changed
CREATE FUNCTION ci_words_kept() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.text_sha256 <> OLD.text_sha256 OR (NEW.text <> OLD.text AND NEW.text <> '(deleted)') THEN
    RAISE EXCEPTION 'the text of a collected version is never changed';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ci_document_versions_kept BEFORE UPDATE ON ci_document_versions FOR EACH ROW EXECUTE FUNCTION ci_words_kept();

-- a statement and the words it rests on never change after they were stored; only its state does
CREATE FUNCTION ci_fact_kept() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.statement, NEW.quote, NEW.fact_key, NEW.document_id, NEW.proposed_by) IS DISTINCT FROM (OLD.statement, OLD.quote, OLD.fact_key, OLD.document_id, OLD.proposed_by)
     AND NEW.statement <> '(deleted) text' THEN
    RAISE EXCEPTION 'a statement is never changed: refuse it and add another one';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER ci_facts_kept BEFORE UPDATE ON ci_facts FOR EACH ROW EXECUTE FUNCTION ci_fact_kept();

CREATE FUNCTION ci_waiting(p_limit integer, p_each integer)
  RETURNS TABLE (tenant_id text, brand_id text, batch_id uuid)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('app.ci_relay', 'on', true);
  RETURN QUERY
  WITH busy AS (SELECT b.tenant_id AS t, count(*) AS n FROM public.ci_batches b WHERE b.state = 'running' AND b.lease_until >= now() GROUP BY 1),
  open AS (
    SELECT b.tenant_id AS t, b.brand_id AS br, b.batch_id AS id,
           row_number() OVER (PARTITION BY b.tenant_id ORDER BY (j.kind = 'refresh') DESC, (b.step = 'list') DESC, b.window_start DESC, b.created_at, b.batch_id) AS turn
      FROM public.ci_batches b JOIN public.ci_jobs j ON j.job_id = b.job_id AND j.tenant_id = b.tenant_id
     WHERE j.state = 'running' AND (b.state = 'waiting' OR (b.state = 'running' AND b.lease_until < now()))
       AND (b.next_try_at IS NULL OR b.next_try_at <= now())
       AND NOT EXISTS (SELECT 1 FROM public.ci_batches s WHERE s.source_id = b.source_id AND s.batch_id <> b.batch_id AND s.state = 'running' AND s.lease_until >= now())
       AND (b.step = 'list' OR NOT EXISTS (SELECT 1 FROM public.ci_batches s WHERE s.job_id = b.job_id AND s.source_id = b.source_id AND s.step = 'list' AND s.state IN ('waiting', 'running')))
       AND NOT EXISTS (SELECT 1 FROM public.ci_sources q WHERE q.source_id = b.source_id AND q.tenant_id = b.tenant_id AND (q.state <> 'approved' OR q.open_again_at > now())))
  SELECT o.t, o.br, o.id FROM open o LEFT JOIN busy USING (t)
   WHERE o.turn + coalesce(busy.n, 0) <= least(greatest(coalesce(p_each, 2), 1), 20)
   ORDER BY o.turn, o.t LIMIT least(greatest(coalesce(p_limit, 10), 1), 200);
  PERFORM set_config('app.ci_relay', '', true);
END $$;

CREATE FUNCTION ci_due(p_limit integer)
  RETURNS TABLE (tenant_id text, brand_id text, what text)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('app.ci_relay', 'on', true);
  RETURN QUERY
  (SELECT p.tenant_id, p.brand_id, 'refresh'::text FROM public.ci_profiles p WHERE p.status = 'active' AND p.next_refresh_at <= now()
    ORDER BY p.next_refresh_at LIMIT least(greatest(coalesce(p_limit, 20), 1), 200))
  UNION ALL
  (SELECT j.tenant_id, j.brand_id, 'budget'::text FROM public.ci_jobs j WHERE j.state = 'budget' ORDER BY j.updated_at LIMIT 200)
  UNION ALL
  (SELECT p.tenant_id, p.brand_id, 'keeping'::text FROM public.ci_profiles p WHERE p.kept_at IS NULL OR p.kept_at < now() - interval '1 day' ORDER BY p.kept_at NULLS FIRST LIMIT 50)
  UNION ALL
  (SELECT DISTINCT j.tenant_id, j.brand_id, 'finish'::text FROM public.ci_jobs j WHERE j.state = 'running'
      AND NOT EXISTS (SELECT 1 FROM public.ci_batches b WHERE b.job_id = j.job_id AND b.tenant_id = j.tenant_id AND b.state IN ('waiting', 'running')) LIMIT 200);
  PERFORM set_config('app.ci_relay', '', true);
END $$;

CREATE FUNCTION ci_model_waiting(p_limit integer)
  RETURNS TABLE (tenant_id text, brand_id text, order_id uuid)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('app.ci_relay', 'on', true);
  RETURN QUERY SELECT o.tenant_id, o.brand_id, o.order_id FROM public.ci_model_orders o
    WHERE o.real AND (o.state = 'waiting' OR (o.state = 'running' AND o.lease_until < now())) ORDER BY o.created_at LIMIT least(greatest(coalesce(p_limit, 5), 1), 50);
  PERFORM set_config('app.ci_relay', '', true);
END $$;
"""
TABLES = ("ci_profiles", "ci_profile_versions", "ci_sources", "ci_jobs", "ci_batches", "ci_documents", "ci_document_versions", "ci_facts", "ci_entities",
          "ci_relations", "ci_gaps", "ci_model_orders", "ci_usage")
ADD_ONLY = ("ci_profile_versions", "ci_usage", "ci_relations")
ERASED = {"ci_profiles": "what a company wants to know about its market", "ci_profile_versions": "the earlier settings of that", "ci_sources": "addresses that were proposed or approved for reading",
          "ci_jobs": "orders to read", "ci_batches": "parts of those orders", "ci_documents": "pages that were found", "ci_document_versions": "texts of pages that were read",
          "ci_facts": "statements with the words they rest on", "ci_entities": "names in those statements", "ci_relations": "how those names belong together",
          "ci_gaps": "questions without an approved answer", "ci_model_orders": "orders to let a model read pages", "ci_usage": "what the reading used"}
RELAY = ("ci_profiles", "ci_jobs", "ci_batches", "ci_sources", "ci_model_orders")
FUNCTIONS = ("ci_waiting(integer, integer)", "ci_due(integer)", "ci_model_waiting(integer)")


def _in(xs: tuple[str, ...]) -> str:
    return ", ".join(f"'{x}'" for x in xs)


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({SCOPE}) WITH CHECK ({SCOPE})")
        op.execute(f'GRANT SELECT, INSERT{"" if t in ADD_ONLY else ", UPDATE"} ON {t} TO "{APP_ROLE}"')
    op.execute(f'GRANT USAGE ON SEQUENCE ci_usage_seq_seq TO "{APP_ROLE}"')
    for t in RELAY:
        op.execute(f"CREATE POLICY {t}_relay ON {t} FOR SELECT TO \"{OWNER_ROLE}\" USING (current_setting('app.ci_relay', true) = 'on')")
    for f in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")
        op.execute(f'GRANT EXECUTE ON FUNCTION {f} TO "{APP_ROLE}"')
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(f"('{t}', 'ERASE', '{w}')" for t, w in ERASED.items())
           + " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT privacy_reach()")
    op.execute("SELECT apply_access_scope()")
    op.execute("ALTER TABLE knowledge_sources DROP CONSTRAINT knowledge_sources_collector_check")
    op.execute(f"ALTER TABLE knowledge_sources ADD CONSTRAINT knowledge_sources_collector_check CHECK (collector IN ({_in((*OLD_COLLECTORS, ENGINE))}))")


def downgrade() -> None:
    op.execute("ALTER TABLE ci_profiles NO FORCE ROW LEVEL SECURITY")
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT 1 FROM ci_profiles) THEN
      RAISE EXCEPTION 'downgrade refused: company profiles are recorded'; END IF; END $$""")
    op.execute("ALTER TABLE ci_profiles FORCE ROW LEVEL SECURITY")
    _rules(f"DELETE FROM privacy_rules WHERE table_name IN ({_in(TABLES)})")
    for f in FUNCTIONS:
        op.execute(f"DROP FUNCTION {f}")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
    for f in ("ci_append_only", "ci_words_kept", "ci_fact_kept"):
        op.execute(f"DROP FUNCTION {f}()")
    op.execute("ALTER TABLE knowledge_sources DROP CONSTRAINT knowledge_sources_collector_check")
    op.execute(f"ALTER TABLE knowledge_sources ADD CONSTRAINT knowledge_sources_collector_check CHECK (collector IN ({_in(OLD_COLLECTORS)}))")
