"""Brand memory intelligence: chunks, embeddings, embedding jobs, reviews, revocations, feedback, proposals
(sandbox, pre-T00, batch 6 lane H). Additive.

* Every table is brand-scoped with the same FORCE RLS predicate as ``memory_items``
  (``tenant_id = app.tenant_id AND brand_id = app.brand_id``).
* Append-only (SELECT, INSERT grant only + ``forbid_mutation`` trigger): ``memory_chunks``, ``memory_chunk_reviews``,
  ``memory_revocations``, ``memory_embeddings``, ``memory_feedback``, ``memory_proposals``. Approval and revocation are
  new rows, never in-place edits.
* ``memory_embedding_jobs`` gets UPDATE, guarded by a trigger: ``PENDING -> SUCCEEDED | REFUSED | FAILED`` only, and
  identity columns immutable.
* ``memory_embeddings.embedding`` is ``vector(VECTOR_DIM)`` with ``VECTOR_DIM`` read from
  ``brain_nexus.memory.embeddings`` (sandbox dimension, not a provider model's; see that module). A CHECK forbids a
  synthetic vector from being an embedding of record.
* ``memory_proposals.status`` can only be ``PROPOSED`` and ``auto_apply`` can only be false: proposals are never
  applied by this schema.
* No ANN index yet (sandbox volumes are tiny; an exact scan is used). Index choice is deferred to real volumes.

Revision ID: 0013_memory_embeddings
Revises: 0010_provider_requests
"""

from alembic import op

from brain_nexus.config.settings import load_settings
from brain_nexus.memory.embeddings import VECTOR_DIM

revision = "0013_memory_embeddings"
down_revision = "0010_provider_requests"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND_PRED = ("tenant_id = current_setting('app.tenant_id', true)"
              " AND brand_id = current_setting('app.brand_id', true)")

DDL = rf"""
CREATE TABLE memory_chunks (
  chunk_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  property_id text NULL,
  document_sha256 text NOT NULL CHECK (document_sha256 ~ '^[0-9a-f]{{64}}$'),
  chunk_index integer NOT NULL CHECK (chunk_index >= 0 AND chunk_index < 10000),
  content text NOT NULL CHECK (length(content) BETWEEN 1 AND 4000),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{{64}}$'),
  normalized_sha256 text NOT NULL CHECK (normalized_sha256 ~ '^[0-9a-f]{{64}}$'),
  source_kind text NOT NULL CHECK (source_kind IN ('brand_document','content','feedback_note','research','manual',
                                                   'import')),
  source_ref text NOT NULL CHECK (length(source_ref) BETWEEN 1 AND 500),
  actor_id text NOT NULL,
  origin text NOT NULL CHECK (origin IN ('human','model','system')),
  model_id text NULL,
  approval_state text NOT NULL CHECK (approval_state IN ('APPROVED','PENDING','REJECTED','NOT_REQUIRED')),
  trust text NOT NULL CHECK (trust IN ('trusted','untrusted','quarantined')),
  domain text NOT NULL CHECK (domain IN ('general','brand','audience','performance','financial')),
  tags text[] NOT NULL DEFAULT '{{}}',
  expires_at timestamptz NULL,
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (origin <> 'model' OR approval_state IN ('PENDING','REJECTED'))
);
CREATE INDEX memory_chunks_scope_idx ON memory_chunks (tenant_id, brand_id, created_at);
CREATE INDEX memory_chunks_hash_idx ON memory_chunks (tenant_id, brand_id, normalized_sha256);

CREATE TABLE memory_chunk_reviews (
  review_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  chunk_id uuid NOT NULL REFERENCES memory_chunks(chunk_id),
  decision text NOT NULL CHECK (decision IN ('APPROVED','REJECTED')),
  reviewer_id text NOT NULL,
  reviewer_human boolean NOT NULL,
  note text NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX memory_chunk_reviews_chunk_idx ON memory_chunk_reviews (chunk_id, created_at);

CREATE TABLE memory_revocations (
  revocation_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  chunk_id uuid NOT NULL UNIQUE REFERENCES memory_chunks(chunk_id),
  reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
  actor_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE memory_embedding_jobs (
  job_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  chunk_id uuid NOT NULL REFERENCES memory_chunks(chunk_id),
  embedder_id text NOT NULL,
  state text NOT NULL CHECK (state IN ('PENDING','SUCCEEDED','REFUSED','FAILED')),
  reason text NULL,
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX memory_embedding_jobs_state_idx ON memory_embedding_jobs (tenant_id, brand_id, state);

CREATE FUNCTION memory_embedding_jobs_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.job_id <> OLD.job_id OR NEW.tenant_id <> OLD.tenant_id OR NEW.brand_id <> OLD.brand_id
     OR NEW.chunk_id <> OLD.chunk_id OR NEW.embedder_id <> OLD.embedder_id OR NEW.synthetic <> OLD.synthetic
     OR NEW.created_at <> OLD.created_at THEN
    RAISE EXCEPTION 'memory_embedding_jobs identity columns are immutable';
  END IF;
  IF NOT (OLD.state = 'PENDING' AND NEW.state IN ('SUCCEEDED','REFUSED','FAILED')) THEN
    RAISE EXCEPTION 'memory_embedding_jobs state % -> % is not allowed', OLD.state, NEW.state;
  END IF;
  NEW.updated_at := now();
  RETURN NEW;
END $$;
CREATE TRIGGER memory_embedding_jobs_guard BEFORE UPDATE ON memory_embedding_jobs
  FOR EACH ROW EXECUTE FUNCTION memory_embedding_jobs_guard();

CREATE TABLE memory_embeddings (
  embedding_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  chunk_id uuid NOT NULL REFERENCES memory_chunks(chunk_id),
  job_id uuid NOT NULL REFERENCES memory_embedding_jobs(job_id),
  embedder_id text NOT NULL,
  dim integer NOT NULL CHECK (dim = {VECTOR_DIM}),
  embedding vector({VECTOR_DIM}) NOT NULL,
  synthetic boolean NOT NULL,
  of_record boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (NOT (synthetic AND of_record)),
  UNIQUE (chunk_id, embedder_id)
);

CREATE TABLE memory_feedback (
  feedback_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  property_id text NULL,
  subject_ref text NOT NULL CHECK (length(subject_ref) BETWEEN 1 AND 300),
  chunk_id uuid NULL REFERENCES memory_chunks(chunk_id),
  signal text NOT NULL CHECK (signal IN ('positive','negative','correction','metric')),
  score double precision NULL CHECK (score IS NULL OR (score >= -1 AND score <= 1)),
  topic text NULL CHECK (topic IS NULL OR topic ~ '^[a-z][a-z0-9_]{{0,63}}$'),
  note text NULL CHECK (note IS NULL OR length(note) <= 2000),
  actor_id text NOT NULL,
  origin text NOT NULL CHECK (origin IN ('human','model','system')),
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX memory_feedback_scope_idx ON memory_feedback (tenant_id, brand_id, created_at);

CREATE TABLE memory_proposals (
  proposal_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('reinforce_topic','avoid_topic','review_stale_knowledge',
                                     'resolve_duplicates')),
  title text NOT NULL CHECK (length(title) BETWEEN 1 AND 300),
  rationale text NOT NULL,
  evidence jsonb NOT NULL,
  status text NOT NULL DEFAULT 'PROPOSED' CHECK (status = 'PROPOSED'),
  auto_apply boolean NOT NULL DEFAULT false CHECK (NOT auto_apply),
  generated_by text NOT NULL,
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
"""

APPEND_ONLY = ["memory_chunks", "memory_chunk_reviews", "memory_revocations", "memory_embeddings",
               "memory_feedback", "memory_proposals"]
TABLES = APPEND_ONLY[:4] + ["memory_embedding_jobs"] + APPEND_ONLY[4:]


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")
    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t}"
                   " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}"
                   " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON memory_embedding_jobs TO {APP_ROLE}")


def downgrade() -> None:
    for t in ["memory_proposals", "memory_feedback", "memory_embeddings", "memory_embedding_jobs",
              "memory_revocations", "memory_chunk_reviews", "memory_chunks"]:
        op.execute(f"DROP TABLE IF EXISTS {t}")
    op.execute("DROP FUNCTION IF EXISTS memory_embedding_jobs_guard()")
