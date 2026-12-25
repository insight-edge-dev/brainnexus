"""Final directive of Mission 44: search by words and by meaning (operator-approved 2026-12-25, beyond RC4).

Additive. ``search_text`` is the form in which stored text is searched (one spelling of Hindi marks); the trigram indexes
over it exist only where the extension may be created, the search gives the same answers without them. ``search_terms``
holds the platform's own groups of words with one meaning. ``semantic_vectors``, ``semantic_queries`` and
``semantic_index_jobs`` hold real embeddings: every vector names its space, and no row of another client is ever reused.
``register_embedding_space`` is the only way application code can register a provider's space: it needs a live development
authorization of a named owner for exactly that model, and records that person.

No statement here reads or changes rows of a table with row security, except the guard of the downgrade, which lifts the
forced row security first (the owner role would otherwise see nothing and the guard would pass on an empty set).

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
TABLES = ("search_terms", "semantic_vectors", "semantic_queries", "semantic_index_jobs")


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
    _table("search_terms", "true", OPERATOR, "SELECT, INSERT, UPDATE")  # words of a language: every client's search uses them
    _table("semantic_vectors", IN_BRAND, IN_BRAND, "SELECT, INSERT, UPDATE, DELETE")
    _table("semantic_queries", TENANT, TENANT, "SELECT, INSERT")
    _table("semantic_index_jobs", IN_BRAND, IN_BRAND, "SELECT, INSERT, UPDATE")
    op.execute(f'CREATE POLICY memory_embedding_spaces_register ON memory_embedding_spaces FOR INSERT TO "{OWNER_ROLE}"'
               " WITH CHECK (true)")
    op.execute(f"REVOKE ALL ON FUNCTION {REGISTER} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {REGISTER} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("ALTER TABLE semantic_vectors NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM semantic_vectors WHERE NOT synthetic) THEN
        RAISE EXCEPTION 'PAID_VECTORS_PRESENT: 0057 cannot be downgraded while paid vectors are stored (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute(f"DROP FUNCTION {REGISTER}")
    op.execute("DROP POLICY memory_embedding_spaces_register ON memory_embedding_spaces")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
    for t, _ in SEARCHED:
        op.execute(f"DROP INDEX IF EXISTS {t}_words")
    op.execute("DROP FUNCTION search_text(text)")  # the extension stays: something else may use it by now
