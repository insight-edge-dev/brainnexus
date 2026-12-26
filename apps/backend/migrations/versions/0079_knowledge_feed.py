"""Mission 45 lane KNOWLEDGE (operator-approved beyond RC4; sandbox, pre-T00): the library of what people feed. Additive.

* ``knowledge_entries``: one piece of knowledge a person feeds (file, text, address, image, transcript) with its scope
  (platform, category, client, brand), for whom it is, how far it is trusted and how long it holds.
* ``knowledge_entry_versions``: each version with the original file, its hash and the text that was read from it.
* ``knowledge_feed_jobs``: the stored work on one version with its true stage. A worker takes a job for a limited time
  (lease), so a stopped worker loses nothing. ``knowledge_feed_waiting(limit)`` (SECURITY DEFINER, pinned
  ``search_path``) names waiting jobs of every client (ids only), through an owner-only policy as in 0051.
* ``knowledge_tries``: what was asked in the Playground and what came back.
* ``client_intelligence_items`` / ``shared_knowledge_items`` stay the only searchable knowledge: an entry's sections are
  items there, with the entry, its version, the agents they are for, trust and the first day they hold. An item with a
  brand is read by that brand alone (row policy). Platform-wide knowledge has no category. New states ``archived`` and
  ``old`` are never read by any search (all of them read ``active`` only).
* ``knowledge_chunks`` stay append-only, except that the text of a deleted entry is taken out (trigger).
* ``knowledge_references``: which entry and version a piece used.

Every new table: ENABLE + FORCE RLS and the tenant predicate; no DELETE, no TRUNCATE for the application role.

Downgrade: refused while entries exist (without the columns a brand's own knowledge would be readable by its sisters).

Revision ID: 0079_knowledge_feed
Revises: 0072_claims_and_withdrawals
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0079_knowledge_feed"
down_revision = "0072_claims_and_withdrawals"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE, OWNER_ROLE = _DB.app_role, _DB.owner_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
PLATFORM = "current_setting('app.platform_admin', true) = 'on'"
NO_BRAND = "coalesce(current_setting('app.brand_id', true), '') = ''"
OWN_BRAND = "brand_id = current_setting('app.brand_id', true)"
ITEMS = ("client_intelligence_items", "shared_knowledge_items")
TABLES = ("knowledge_entries", "knowledge_entry_versions", "knowledge_feed_jobs")
GRANTED = ("EXISTS (SELECT 1 FROM brand_knowledge_grants g WHERE g.tenant_id = client_intelligence_items.tenant_id"
           " AND g.brand_id = current_setting('app.brand_id', true) AND g.status = 'active'"
           " AND (g.node_id IS NULL OR (client_intelligence_items.node_id IS NOT NULL"
           " AND g.node_id = ANY (taxonomy_lineage(client_intelligence_items.node_id)))))")
WAITING = "knowledge_feed_waiting(integer)"

DDL = """
CREATE TABLE knowledge_entries (
  entry_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  level text NOT NULL CHECK (level IN ('shared', 'client')),
  brand_id text NULL REFERENCES brands(brand_id),
  node_id uuid NULL REFERENCES taxonomy_nodes(node_id),
  kind text NOT NULL CHECK (kind IN ('file', 'text', 'address', 'image', 'transcript')),
  title text NOT NULL CHECK (length(btrim(title)) BETWEEN 1 AND 300),
  description text NULL CHECK (length(description) <= 4000),
  tags text[] NOT NULL DEFAULT '{}' CHECK (cardinality(tags) <= 20),
  agents text[] NOT NULL DEFAULT '{}' CHECK (cardinality(agents) <= 100),
  owner text NOT NULL CHECK (length(btrim(owner)) BETWEEN 1 AND 200),
  trust text NOT NULL DEFAULT 'normal' CHECK (trust IN ('high', 'normal', 'low')),
  permission_basis text NOT NULL
      CHECK (permission_basis IN ('own_property', 'public_api_terms', 'licensed', 'client_supplied', 'open_license')),
  source_url text NULL CHECK (length(source_url) <= 2048),
  valid_from timestamptz NULL,
  valid_until timestamptz NULL,
  status text NOT NULL DEFAULT 'preparing' CHECK (status IN ('preparing', 'active', 'archived', 'deleted')),
  current_version integer NULL CHECK (current_version >= 1),
  synthetic boolean NOT NULL DEFAULT false,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  ended_by text NULL,
  ended_at timestamptz NULL,
  end_reason text NULL CHECK (length(end_reason) <= 500),
  CONSTRAINT knowledge_entries_scope_key UNIQUE (entry_id, tenant_id),
  CONSTRAINT knowledge_entries_shared_check CHECK (level = 'client' OR (brand_id IS NULL AND permission_basis <> 'client_supplied')),
  CONSTRAINT knowledge_entries_dates_check CHECK (valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from),
  CONSTRAINT knowledge_entries_active_check CHECK (status <> 'active' OR current_version IS NOT NULL),
  CONSTRAINT knowledge_entries_end_check CHECK ((status IN ('archived', 'deleted')) = (ended_by IS NOT NULL AND ended_at IS NOT NULL))
);
CREATE INDEX idx_knowledge_entries_list ON knowledge_entries (tenant_id, level, updated_at DESC);
CREATE TRIGGER knowledge_entries_brand_of_tenant BEFORE INSERT OR UPDATE ON knowledge_entries
  FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant();

CREATE TABLE knowledge_entry_versions (
  version_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  entry_id uuid NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  level text NOT NULL CHECK (level IN ('shared', 'client')),
  brand_id text NULL,
  version integer NOT NULL CHECK (version BETWEEN 1 AND 1000),
  filename text NULL CHECK (length(filename) BETWEEN 1 AND 200),
  media_type text NOT NULL CHECK (length(media_type) BETWEEN 1 AND 120),
  byte_size integer NOT NULL CHECK (byte_size >= 0),
  sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  original bytea NULL,
  extractor text NULL CHECK (length(extractor) <= 64),
  sections jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(sections) = 'array'),
  char_count integer NOT NULL DEFAULT 0 CHECK (char_count >= 0),
  truncated boolean NOT NULL DEFAULT false,
  measured jsonb NOT NULL DEFAULT '{}'::jsonb,
  status text NOT NULL DEFAULT 'preparing' CHECK (status IN ('preparing', 'review', 'current', 'old', 'failed', 'erased')),
  review_state text NOT NULL DEFAULT 'unreviewed' CHECK (review_state IN ('unreviewed', 'approved', 'rejected')),
  reviewed_by text NULL,
  reviewed_at timestamptz NULL,
  review_note text NULL CHECK (length(review_note) <= 1000),
  note text NULL CHECK (length(note) <= 500),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (entry_id, tenant_id) REFERENCES knowledge_entries (entry_id, tenant_id),
  CONSTRAINT knowledge_entry_versions_once UNIQUE (entry_id, version),
  CONSTRAINT knowledge_entry_versions_review_check CHECK (
      (review_state = 'unreviewed') = (reviewed_by IS NULL) AND (reviewed_by IS NULL) = (reviewed_at IS NULL)),
  CONSTRAINT knowledge_entry_versions_independent CHECK (review_state <> 'approved' OR reviewed_by <> created_by),
  CONSTRAINT knowledge_entry_versions_erased CHECK (status <> 'erased' OR (original IS NULL AND sections = '[]'::jsonb))
);
CREATE UNIQUE INDEX knowledge_entry_versions_one_current ON knowledge_entry_versions (entry_id) WHERE status = 'current';
CREATE INDEX idx_knowledge_entry_versions_hash ON knowledge_entry_versions (tenant_id, sha256);

CREATE TABLE knowledge_feed_jobs (
  job_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  level text NOT NULL CHECK (level IN ('shared', 'client')),
  brand_id text NULL,
  entry_id uuid NOT NULL,
  version integer NOT NULL,
  batch_id uuid NOT NULL,
  action text NOT NULL CHECK (action IN ('add', 'new_version', 'again', 'refresh')),
  stage text NOT NULL DEFAULT 'queued'
      CHECK (stage IN ('uploaded', 'queued', 'extracting', 'checking', 'indexing', 'ready', 'review', 'failed', 'stopped')),
  error_code text NULL CHECK (length(error_code) <= 64),
  error_text text NULL CHECK (length(error_text) <= 500),
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 100),
  worker text NULL CHECK (length(worker) <= 200),
  lease_until timestamptz NULL,
  next_try_at timestamptz NULL,
  history jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(history) = 'array'),
  request_key text NULL CHECK (length(request_key) <= 200),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz NULL,
  FOREIGN KEY (entry_id, version) REFERENCES knowledge_entry_versions (entry_id, version),
  CONSTRAINT knowledge_feed_jobs_failed_check CHECK ((stage = 'failed') = (error_code IS NOT NULL)),
  CONSTRAINT knowledge_feed_jobs_end_check CHECK ((stage IN ('ready', 'review', 'failed', 'stopped')) = (finished_at IS NOT NULL))
);
CREATE UNIQUE INDEX knowledge_feed_jobs_request ON knowledge_feed_jobs (tenant_id, request_key) WHERE request_key IS NOT NULL;
CREATE UNIQUE INDEX knowledge_feed_jobs_one_open ON knowledge_feed_jobs (entry_id) WHERE finished_at IS NULL;
CREATE INDEX idx_knowledge_feed_jobs_open ON knowledge_feed_jobs (created_at) WHERE finished_at IS NULL;
CREATE INDEX idx_knowledge_feed_jobs_list ON knowledge_feed_jobs (tenant_id, level, created_at DESC);

CREATE TABLE knowledge_tries (
  try_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  question text NOT NULL CHECK (length(btrim(question)) BETWEEN 1 AND 4000),
  filters jsonb NOT NULL DEFAULT '{}'::jsonb,
  hits jsonb NOT NULL DEFAULT '[]'::jsonb,
  search_mode text NOT NULL CHECK (search_mode IN ('words', 'meaning')),
  brief jsonb NULL,
  compared jsonb NULL,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_knowledge_tries_brand ON knowledge_tries (tenant_id, brand_id, created_at DESC);
CREATE TRIGGER knowledge_tries_brand_of_tenant BEFORE INSERT ON knowledge_tries
  FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant();
CREATE TRIGGER knowledge_tries_append_only BEFORE UPDATE OR DELETE ON knowledge_tries
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER knowledge_tries_no_truncate BEFORE TRUNCATE ON knowledge_tries
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION knowledge_chunks_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.content = '(deleted)' AND NEW.chunk_id = OLD.chunk_id AND NEW.tenant_id = OLD.tenant_id
     AND NEW.level = OLD.level AND NEW.item_id = OLD.item_id AND NEW.seq = OLD.seq AND NEW.content_sha256 = OLD.content_sha256
     AND NEW.space_id = OLD.space_id AND NEW.dim = OLD.dim AND NEW.embedding_synthetic = OLD.embedding_synthetic
     AND NEW.created_at = OLD.created_at AND (
       EXISTS (SELECT 1 FROM client_intelligence_items i WHERE i.item_id = OLD.item_id AND i.status = 'revoked' AND i.content = '(deleted)')
       OR EXISTS (SELECT 1 FROM shared_knowledge_items i WHERE i.item_id = OLD.item_id AND i.status = 'revoked' AND i.content = '(deleted)'))
  THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'knowledge_chunks is append-only: only the text of a deleted entry is taken out' USING ERRCODE = 'P0001';
END $$;

CREATE FUNCTION knowledge_feed_waiting(p_limit integer)
  RETURNS TABLE (tenant_id text, level text, job_id uuid)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('app.knowledge_feed_relay', 'on', true);
  RETURN QUERY SELECT j.tenant_id, j.level, j.job_id FROM public.knowledge_feed_jobs j
   WHERE j.finished_at IS NULL AND (j.lease_until IS NULL OR j.lease_until < now())
     AND (j.next_try_at IS NULL OR j.next_try_at <= now())
   ORDER BY j.created_at LIMIT least(greatest(coalesce(p_limit, 20), 1), 200);
  PERFORM set_config('app.knowledge_feed_relay', '', true);
END $$;
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({TENANT} AND ({NO_BRAND} OR {OWN_BRAND}))")
        write = f"{TENANT} AND {NO_BRAND} AND (level = 'client' OR {PLATFORM})"
        op.execute(f"CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({write})")
        op.execute(f"CREATE POLICY {t}_update ON {t} FOR UPDATE USING ({write}) WITH CHECK ({write})")
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {t} TO {APP_ROLE}")
    op.execute("ALTER TABLE knowledge_tries ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE knowledge_tries FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY knowledge_tries_brand ON knowledge_tries USING ({TENANT} AND {OWN_BRAND})"
               f" WITH CHECK ({TENANT} AND {OWN_BRAND})")
    op.execute(f"GRANT SELECT, INSERT ON knowledge_tries TO {APP_ROLE}")
    op.execute(f'CREATE POLICY knowledge_feed_jobs_relay ON knowledge_feed_jobs FOR SELECT TO "{OWNER_ROLE}"'
               " USING (current_setting('app.knowledge_feed_relay', true) = 'on')")
    op.execute(f"REVOKE ALL ON FUNCTION {WAITING} FROM PUBLIC")
    op.execute(f'GRANT EXECUTE ON FUNCTION {WAITING} TO "{APP_ROLE}"')

    op.execute("DROP TRIGGER knowledge_chunks_append_only ON knowledge_chunks")
    op.execute("CREATE TRIGGER knowledge_chunks_append_only BEFORE UPDATE OR DELETE ON knowledge_chunks"
               " FOR EACH ROW EXECUTE FUNCTION knowledge_chunks_guard()")
    op.execute(f"CREATE POLICY knowledge_chunks_take_out ON knowledge_chunks FOR UPDATE USING ({TENANT} AND {NO_BRAND} AND"
               f" (level = 'client' OR {PLATFORM})) WITH CHECK ({TENANT} AND {NO_BRAND} AND (level = 'client' OR {PLATFORM}))")
    op.execute(f"GRANT UPDATE ON knowledge_chunks TO {APP_ROLE}")
    for t in ITEMS:
        op.execute(f"ALTER TABLE {t} DROP CONSTRAINT {t}_status_check")
        op.execute(f"""ALTER TABLE {t}
          ADD CONSTRAINT {t}_status_check CHECK (status IN ('active', 'quarantined', 'revoked', 'archived', 'old')),
          ADD COLUMN entry_id uuid NULL,
          ADD COLUMN entry_version integer NULL,
          ADD COLUMN section integer NULL CHECK (section >= 1),
          ADD COLUMN agents text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(agents) <= 100),
          ADD COLUMN trust text NOT NULL DEFAULT 'normal' CHECK (trust IN ('high', 'normal', 'low')),
          ADD COLUMN valid_from timestamptz NULL,
          ADD CONSTRAINT {t}_entry_check CHECK ((entry_id IS NULL) = (entry_version IS NULL)),
          ADD CONSTRAINT {t}_entry_fkey FOREIGN KEY (entry_id, entry_version)
              REFERENCES knowledge_entry_versions (entry_id, version)""")
        op.execute(f"CREATE INDEX idx_{t}_entry ON {t} (entry_id, entry_version) WHERE entry_id IS NOT NULL")
    op.execute("ALTER TABLE client_intelligence_items ADD COLUMN brand_id text NULL REFERENCES brands(brand_id)")
    op.execute("CREATE TRIGGER client_intelligence_items_brand_of_tenant BEFORE INSERT OR UPDATE ON client_intelligence_items"
               " FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant()")
    op.execute("DROP POLICY client_intelligence_items_read ON client_intelligence_items")
    op.execute(f"CREATE POLICY client_intelligence_items_read ON client_intelligence_items FOR SELECT"
               f" USING ({TENANT} AND ({NO_BRAND} OR {OWN_BRAND} OR (brand_id IS NULL AND {GRANTED})))")
    op.execute("""
ALTER TABLE shared_knowledge_items
  ALTER COLUMN node_id DROP NOT NULL,
  DROP CONSTRAINT shared_knowledge_items_source_kind_check,
  DROP CONSTRAINT shared_knowledge_items_kind_check,
  DROP CONSTRAINT shared_knowledge_items_independent_review,
  ADD CONSTRAINT shared_knowledge_items_source_kind_check CHECK (source_kind IN ('curated_source', 'promotion', 'library')),
  ADD CONSTRAINT shared_knowledge_items_kind_check CHECK (
      ((source_kind = 'curated_source') = (source_id IS NOT NULL)) AND ((source_kind = 'promotion') = (promotion_id IS NOT NULL))
      AND ((source_kind = 'library') = (entry_id IS NOT NULL)) AND (node_id IS NOT NULL OR source_kind = 'library')),
  ADD CONSTRAINT shared_knowledge_items_independent_review CHECK (
      source_kind = 'promotion' OR review_state <> 'approved' OR reviewed_by <> created_by)""")
    op.execute("ALTER TABLE knowledge_references ADD COLUMN entry_id uuid NULL, ADD COLUMN entry_version integer NULL")
    # 0067 (rows of brands that are not open to a person): this revision may run before or after it
    op.execute("DO $$ BEGIN IF to_regprocedure('apply_access_scope()') IS NOT NULL THEN PERFORM apply_access_scope(); END IF; END $$")


def downgrade() -> None:
    op.execute("ALTER TABLE knowledge_entries NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM knowledge_entries) THEN
    RAISE EXCEPTION 'KNOWLEDGE_ENTRIES_PRESENT: 0079 cannot be downgraded while the library holds entries';
  END IF;
END $$""")
    op.execute("DROP TRIGGER knowledge_chunks_append_only ON knowledge_chunks")
    op.execute("CREATE TRIGGER knowledge_chunks_append_only BEFORE UPDATE OR DELETE ON knowledge_chunks"
               " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute("DROP FUNCTION knowledge_chunks_guard()")
    op.execute("DROP POLICY knowledge_chunks_take_out ON knowledge_chunks")
    op.execute("ALTER TABLE knowledge_references DROP COLUMN entry_version, DROP COLUMN entry_id")
    op.execute("""
ALTER TABLE shared_knowledge_items
  DROP CONSTRAINT shared_knowledge_items_independent_review,
  DROP CONSTRAINT shared_knowledge_items_kind_check,
  DROP CONSTRAINT shared_knowledge_items_source_kind_check,
  ADD CONSTRAINT shared_knowledge_items_source_kind_check CHECK (source_kind IN ('curated_source', 'promotion')),
  ADD CONSTRAINT shared_knowledge_items_kind_check CHECK (
      ((source_kind = 'curated_source') = (source_id IS NOT NULL)) AND ((source_kind = 'promotion') = (promotion_id IS NOT NULL))),
  ADD CONSTRAINT shared_knowledge_items_independent_review CHECK (
      source_kind <> 'curated_source' OR review_state <> 'approved' OR reviewed_by <> created_by),
  ALTER COLUMN node_id SET NOT NULL""")
    op.execute("DROP POLICY client_intelligence_items_read ON client_intelligence_items")
    op.execute(f"CREATE POLICY client_intelligence_items_read ON client_intelligence_items FOR SELECT"
               f" USING ({TENANT} AND ({NO_BRAND} OR {GRANTED}))")
    op.execute("DROP TRIGGER client_intelligence_items_brand_of_tenant ON client_intelligence_items")
    op.execute("DROP POLICY IF EXISTS access_scope ON client_intelligence_items")  # it reads the column that goes
    op.execute("ALTER TABLE client_intelligence_items DROP COLUMN brand_id")
    for t in ITEMS:
        op.execute(f"ALTER TABLE {t} DROP CONSTRAINT {t}_entry_fkey, DROP CONSTRAINT {t}_entry_check, DROP COLUMN valid_from,"
                   " DROP COLUMN trust, DROP COLUMN agents, DROP COLUMN section, DROP COLUMN entry_version, DROP COLUMN entry_id,"
                   f" DROP CONSTRAINT {t}_status_check")
        op.execute(f"ALTER TABLE {t} ADD CONSTRAINT {t}_status_check CHECK (status IN ('active', 'quarantined', 'revoked'))")
    op.execute(f"DROP FUNCTION {WAITING}")
    for t in ("knowledge_tries", *reversed(TABLES)):
        op.execute(f"DROP TABLE {t}")
