"""Final directive of Mission 44: search by words and by meaning, the content strategy of a brand, the time of a decision
(operator-approved 2026-12-25, beyond RC4; the decision time closes a field of the RC4 decision record).

Additive. ``search_text`` is the form in which stored text is searched (one spelling of Hindi marks); the trigram indexes
over it exist only where the extension may be created, the search gives the same answers without them. ``search_terms``
holds the platform's own groups of words with one meaning. ``semantic_vectors``, ``semantic_queries`` and
``semantic_index_jobs`` hold real embeddings: every vector names its space, and no row of another client is ever reused.
``register_embedding_space`` is the only way application code can register a provider's space: it needs a live development
authorization of a named owner for exactly that model, and records that person.

``content_strategies`` holds the versions of a brand's strategy. A version that left the draft state never changes its
content, and nobody decides about a version they wrote (the database refuses both). ``content_calendar_entries.strategy_ref``
names the version a planned item followed. ``approvals.decided_at`` is set by the database at the moment a decision is
recorded; decisions made before this revision keep no time, because none was recorded.

No statement here reads or changes rows of a table with row security, except the guards of the downgrade, which lift the
forced row security first (the owner role would otherwise see nothing and a guard would pass on an empty set).

Revision ID: 0057_final_directive
Revises: 0056_speech_models_and_credits
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0057_final_directive"
down_revision = "0056_speech_models_and_credits"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE, OWNER_ROLE = _DB.app_role, _DB.owner_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
BRAND = "coalesce(current_setting('app.brand_id', true), '')"
IN_BRAND = f"{TENANT} AND (brand_id IS NULL OR {BRAND} = '' OR brand_id = {BRAND})"
OPERATOR = f"(current_setting('app.platform_admin', true) = 'on' AND {TENANT})"
SHA = "~ '^[0-9a-f]{64}$'"
REGISTER = "register_embedding_space(text, text, integer)"
SEARCHED = (("shared_knowledge_items", "(title || ' ' || content)"), ("client_intelligence_items", "(title || ' ' || content)"),
            ("memory_chunks", "content"), ("memory_items", "(coalesce(title, '') || ' ' || content)"))

SEARCH = rf"""
CREATE FUNCTION search_text(p text) RETURNS text LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
  SELECT translate(lower(normalize(p, NFKC)), U&'\0901\093C\200B\200C\200D\FEFF', U&'\0902') $$;

CREATE TABLE search_terms (
  key text PRIMARY KEY CHECK (key ~ '^[a-z][a-z0-9_]{{0,63}}$'),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  en text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(en) <= 40),
  hi text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(hi) <= 40),
  active boolean NOT NULL DEFAULT true,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  updated_by text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (NOT active OR cardinality(en) + cardinality(hi) >= 1)
);

CREATE TABLE semantic_vectors (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  level text NOT NULL CHECK (level IN ('shared', 'client', 'brand_chunk', 'brand_item')),
  item_id uuid NOT NULL,
  seq integer NOT NULL CHECK (seq >= 0),
  item_sha256 text NOT NULL CHECK (item_sha256 {SHA}),
  passage_sha256 text NOT NULL CHECK (passage_sha256 {SHA}),
  space_id text NOT NULL,
  dim integer NOT NULL,
  embedding vector NOT NULL CHECK (vector_dims(embedding) = dim),
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, space_id, level, item_id, seq),
  FOREIGN KEY (space_id, dim) REFERENCES memory_embedding_spaces (space_id, dim),
  CHECK ((level IN ('brand_chunk', 'brand_item')) = (brand_id IS NOT NULL))
);
CREATE INDEX semantic_vectors_passage ON semantic_vectors (tenant_id, space_id, passage_sha256);

CREATE TABLE semantic_queries (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  space_id text NOT NULL,
  query_sha256 text NOT NULL CHECK (query_sha256 {SHA}),
  dim integer NOT NULL,
  embedding vector NOT NULL CHECK (vector_dims(embedding) = dim),
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, space_id, query_sha256),
  FOREIGN KEY (space_id, dim) REFERENCES memory_embedding_spaces (space_id, dim)
);

CREATE TABLE semantic_index_jobs (
  job_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  levels text[] NOT NULL CHECK (cardinality(levels) >= 1),
  space_id text NOT NULL,
  status text NOT NULL CHECK (status IN ('RUNNING', 'PAUSED', 'FINISHED')),
  attempts integer NOT NULL DEFAULT 1 CHECK (attempts >= 1),
  passages integer NOT NULL CHECK (passages >= 0),
  done integer NOT NULL DEFAULT 0 CHECK (done >= 0),
  reused integer NOT NULL DEFAULT 0 CHECK (reused >= 0),
  batches integer NOT NULL DEFAULT 0 CHECK (batches >= 0),
  estimated_microcredits bigint NULL CHECK (estimated_microcredits >= 0),
  spent_microcredits bigint NOT NULL DEFAULT 0 CHECK (spent_microcredits >= 0),
  reason text NULL CHECK (length(reason) <= 500),
  started_by text NOT NULL,
  started_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz NULL,
  CHECK ((status = 'FINISHED') = (finished_at IS NOT NULL))
);
CREATE UNIQUE INDEX semantic_index_jobs_open ON semantic_index_jobs (tenant_id, coalesce(brand_id, ''), space_id)
  WHERE status IN ('RUNNING', 'PAUSED');

CREATE FUNCTION register_embedding_space(p_provider text, p_model text, p_dim integer) RETURNS text
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE v_id text := p_provider || ':' || p_model || ':' || p_dim; v_who text;
BEGIN
  SELECT a.actor_id INTO v_who FROM public.development_authorizations a
   WHERE a.tenant_id = current_setting('app.tenant_id', true) AND a.provider_id = p_provider AND a.kind = 'AUTHORIZE'
     AND p_model = ANY (a.allowed_models) AND cardinality(public.development_problems(a.seq, 0, NULL, 0)) = 0
   ORDER BY a.seq DESC LIMIT 1;
  IF v_who IS NULL THEN
    RAISE EXCEPTION 'EMBEDDING_MODEL_NOT_AUTHORIZED: no live authorization of a named owner covers this model';
  END IF;
  INSERT INTO public.memory_embedding_spaces (space_id, tenant_id, provider, model_id, dim, normalization, status, synthetic,
                                              verified_by, verified_at, docs_ref)
  VALUES (v_id, NULL, p_provider, p_model, p_dim, 'l2', 'VERIFIED', false, v_who, now(),
          'owner''s development authorization for this model')
  ON CONFLICT (space_id) DO NOTHING;
  RETURN v_id;
END $$;
"""

STRATEGY = rf"""
CREATE TABLE content_strategies (
  strategy_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  version integer NOT NULL CHECK (version >= 1),
  status text NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT', 'SUBMITTED', 'APPROVED', 'REJECTED', 'WITHDRAWN')),
  payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
  payload_sha256 text NOT NULL CHECK (payload_sha256 {SHA}),
  source text NOT NULL CHECK (source IN ('person', 'proposal')),
  basis jsonb NOT NULL DEFAULT '{{}}',
  valid_from date NULL,
  valid_to date NULL,
  created_by text NOT NULL,
  edited_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  submitted_at timestamptz NULL,
  decided_by text NULL,
  decided_at timestamptz NULL,
  decision_note text NULL CHECK (length(decision_note) <= 1000),
  UNIQUE (tenant_id, brand_id, version),
  CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from),
  CHECK ((status IN ('APPROVED', 'REJECTED')) <= (decided_by IS NOT NULL AND decided_at IS NOT NULL)),
  CHECK (status <> 'APPROVED' OR valid_from IS NOT NULL),
  CHECK (decided_by IS NULL OR status = 'WITHDRAWN' OR (decided_by <> created_by AND decided_by <> edited_by))
);
CREATE UNIQUE INDEX content_strategies_open ON content_strategies (tenant_id, brand_id) WHERE status IN ('DRAFT', 'SUBMITTED');

CREATE FUNCTION content_strategies_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.brand_id <> OLD.brand_id OR NEW.version <> OLD.version
     OR NEW.created_by <> OLD.created_by THEN
    RAISE EXCEPTION 'STRATEGY_IMMUTABLE: the identity of a strategy version never changes';
  END IF;
  IF OLD.status <> 'DRAFT' AND (NEW.payload <> OLD.payload OR NEW.payload_sha256 <> OLD.payload_sha256
     OR NEW.edited_by <> OLD.edited_by OR NEW.valid_from IS DISTINCT FROM OLD.valid_from
     OR NEW.valid_to IS DISTINCT FROM OLD.valid_to) THEN
    RAISE EXCEPTION 'STRATEGY_IMMUTABLE: a submitted version does not change; write a new version';
  END IF;
  IF NEW.status <> OLD.status AND NOT ((OLD.status, NEW.status) IN (('DRAFT', 'SUBMITTED'), ('DRAFT', 'WITHDRAWN'),
     ('SUBMITTED', 'APPROVED'), ('SUBMITTED', 'REJECTED'), ('SUBMITTED', 'WITHDRAWN'), ('APPROVED', 'WITHDRAWN'))) THEN
    RAISE EXCEPTION 'STRATEGY_TRANSITION: % to % is not possible', OLD.status, NEW.status;
  END IF;
  NEW.updated_at := now();
  RETURN NEW;
END $$;
CREATE TRIGGER content_strategies_guard BEFORE UPDATE ON content_strategies FOR EACH ROW EXECUTE FUNCTION content_strategies_guard();

ALTER TABLE content_calendar_entries ADD COLUMN strategy_ref text NULL CHECK (length(strategy_ref) <= 200);
ALTER TABLE approvals ADD COLUMN decided_at timestamptz NULL;
CREATE FUNCTION approvals_decided_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    NEW.decided_at := CASE WHEN NEW.decision IN ('GO', 'REJECTED') THEN now() END;
  ELSIF NEW.decision IN ('GO', 'REJECTED') AND NEW.decision <> OLD.decision THEN
    NEW.decided_at := now();
  ELSE
    NEW.decided_at := OLD.decided_at;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER approvals_decided_at BEFORE INSERT OR UPDATE ON approvals FOR EACH ROW EXECUTE FUNCTION approvals_decided_at();
"""

TRIGRAMS = "\n".join(f"  CREATE INDEX {t}_words ON {t} USING gin (search_text({body}) gin_trgm_ops);" for t, body in SEARCHED)
INDEXES = f"""
DO $do$
BEGIN
  BEGIN
    CREATE EXTENSION IF NOT EXISTS pg_trgm;
  EXCEPTION WHEN insufficient_privilege OR undefined_file OR feature_not_supported THEN
    RAISE NOTICE 'pg_trgm is not available: the search works without its indexes';
    RETURN;
  END;
{TRIGRAMS}
END $do$;
"""
TABLES = ("content_strategies", "search_terms", "semantic_vectors", "semantic_queries", "semantic_index_jobs")


def _table(t: str, read: str, write: str, grants: str) -> None:
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({read})")
    op.execute(f"CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({write})")
    if "UPDATE" in grants:
        op.execute(f"CREATE POLICY {t}_update ON {t} FOR UPDATE USING ({write}) WITH CHECK ({write})")
    if "DELETE" in grants:
        op.execute(f"CREATE POLICY {t}_delete ON {t} FOR DELETE USING ({write})")
    op.execute(f"GRANT {grants} ON {t} TO {APP_ROLE}")


def upgrade() -> None:
    op.execute(SEARCH)
    op.execute(INDEXES)
    op.execute(STRATEGY)
    _table("content_strategies", f"{TENANT} AND ({BRAND} = '' OR brand_id = {BRAND})",
           f"{TENANT} AND ({BRAND} = '' OR brand_id = {BRAND})", "SELECT, INSERT, UPDATE")
    _table("search_terms", "true", OPERATOR, "SELECT, INSERT, UPDATE")  # words of a language: every client's search uses them
    _table("semantic_vectors", IN_BRAND, IN_BRAND, "SELECT, INSERT, UPDATE, DELETE")
    _table("semantic_queries", TENANT, TENANT, "SELECT, INSERT")
    _table("semantic_index_jobs", IN_BRAND, IN_BRAND, "SELECT, INSERT, UPDATE")
    op.execute(f'CREATE POLICY memory_embedding_spaces_register ON memory_embedding_spaces FOR INSERT TO "{OWNER_ROLE}"'
               " WITH CHECK (true)")
    op.execute(f"REVOKE ALL ON FUNCTION {REGISTER} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {REGISTER} TO {APP_ROLE}")


def downgrade() -> None:
    for t in ("semantic_vectors", "content_strategies"):  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM semantic_vectors WHERE NOT synthetic) THEN
        RAISE EXCEPTION 'PAID_VECTORS_PRESENT: 0057 cannot be downgraded while paid vectors are stored (nothing is deleted)';
      END IF;
      IF EXISTS (SELECT 1 FROM content_strategies) THEN
        RAISE EXCEPTION 'STRATEGIES_PRESENT: 0057 cannot be downgraded while content strategies are stored (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute("DROP TRIGGER approvals_decided_at ON approvals")
    op.execute("DROP FUNCTION approvals_decided_at()")
    op.execute("ALTER TABLE approvals DROP COLUMN decided_at")
    op.execute("ALTER TABLE content_calendar_entries DROP COLUMN strategy_ref")
    op.execute(f"DROP FUNCTION {REGISTER}")
    op.execute("DROP POLICY memory_embedding_spaces_register ON memory_embedding_spaces")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
    op.execute("DROP FUNCTION content_strategies_guard()")
    for t, _ in SEARCHED:
        op.execute(f"DROP INDEX IF EXISTS {t}_words")
    op.execute("DROP FUNCTION search_text(text)")  # the extension stays: something else may use it by now
