"""Embedding-space registry; every memory embedding bound to one space (sandbox, pre-T00, batch 7 lane F). Additive.

* ``memory_embedding_spaces``: one row per (provider, model, dimension, normalization). ``status`` is
  ``PROPOSED | VERIFIED | DISABLED``; a non-synthetic space can only be ``VERIFIED`` with a named human verifier and a
  time (CHECK); a non-synthetic space must name its model. Seeded with the deterministic local test space
  ``synthetic-hash-v1`` (64 dims, L2, synthetic). No provider space is seeded: model ids live in local config only.
  FORCE RLS with a tenant predicate: global rows (``tenant_id IS NULL``) are visible to every tenant, tenant rows only
  to that tenant. The app role can only SELECT (registration/verification is an owner action, not app code).
* ``memory_embeddings``: new ``space_id`` (existing rows: ``synthetic-hash-v1``, which is the only embedder that ever
  wrote rows), ``CHECK (space_id = embedder_id)``, composite FK ``(space_id, dim)`` to the registry, the fixed
  ``dim = 64`` CHECK is replaced by ``CHECK (vector_dims(embedding) = dim)`` and the column becomes dimension-less
  ``vector`` so another (verified) space can be stored later without mixing: a row's dimension always equals its
  space's dimension, and similarity queries filter on one space.
  ``ADD COLUMN ... DEFAULT`` and ``ALTER TYPE`` do not fire the append-only row triggers; no row is updated or deleted.

Revision ID: 0015_memory_spaces
Revises: 0012_memory_embeddings
"""

from alembic import op

from brain_nexus.config.settings import load_settings
from brain_nexus.memory.embeddings import VECTOR_DIM

revision = "0015_memory_spaces"
down_revision = "0012_memory_embeddings"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "(tenant_id IS NULL OR tenant_id = current_setting('app.tenant_id', true))"

DDL = rf"""
CREATE TABLE memory_embedding_spaces (
  space_id text PRIMARY KEY CHECK (space_id ~ '^[a-z0-9][a-z0-9:._-]{{0,199}}$'),
  tenant_id text NULL REFERENCES tenants(tenant_id),
  provider text NOT NULL CHECK (length(provider) BETWEEN 1 AND 64),
  model_id text NULL CHECK (model_id IS NULL OR length(model_id) BETWEEN 1 AND 200),
  dim integer NOT NULL CHECK (dim BETWEEN 1 AND 16000),
  normalization text NOT NULL CHECK (normalization IN ('l2','none')),
  status text NOT NULL CHECK (status IN ('PROPOSED','VERIFIED','DISABLED')),
  synthetic boolean NOT NULL,
  verified_by text NULL,
  verified_at timestamptz NULL,
  docs_ref text NULL CHECK (docs_ref IS NULL OR length(docs_ref) <= 500),
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (synthetic OR model_id IS NOT NULL),
  CHECK (status <> 'VERIFIED' OR synthetic OR (verified_by IS NOT NULL AND verified_at IS NOT NULL)),
  UNIQUE (space_id, dim)
);
INSERT INTO memory_embedding_spaces (space_id, tenant_id, provider, model_id, dim, normalization, status, synthetic,
                                     docs_ref)
VALUES ('synthetic-hash-v1', NULL, 'local', NULL, {VECTOR_DIM}, 'l2', 'VERIFIED', true,
        'brain_nexus.memory.embeddings.SyntheticHashingEmbedder (deterministic sandbox test space)');

ALTER TABLE memory_embeddings ADD COLUMN space_id text NOT NULL DEFAULT 'synthetic-hash-v1';
ALTER TABLE memory_embeddings ALTER COLUMN space_id DROP DEFAULT;
ALTER TABLE memory_embeddings DROP CONSTRAINT memory_embeddings_dim_check;
ALTER TABLE memory_embeddings ALTER COLUMN embedding TYPE vector;
ALTER TABLE memory_embeddings ADD CONSTRAINT memory_embeddings_space_is_embedder CHECK (space_id = embedder_id);
ALTER TABLE memory_embeddings ADD CONSTRAINT memory_embeddings_dim_matches_vector
  CHECK (vector_dims(embedding) = dim);
ALTER TABLE memory_embeddings ADD CONSTRAINT memory_embeddings_space_fk
  FOREIGN KEY (space_id, dim) REFERENCES memory_embedding_spaces (space_id, dim);
CREATE INDEX memory_embeddings_space_idx ON memory_embeddings (tenant_id, brand_id, space_id);
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute("ALTER TABLE memory_embedding_spaces ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE memory_embedding_spaces FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY memory_embedding_spaces_read ON memory_embedding_spaces FOR SELECT"
               f" USING ({TENANT_PRED})")
    op.execute(f"GRANT SELECT ON memory_embedding_spaces TO {APP_ROLE}")


def downgrade() -> None:
    # Only valid while every stored vector is in the 64-dim synthetic space (true until a real space is verified).
    op.execute("DROP INDEX IF EXISTS memory_embeddings_space_idx")
    op.execute("ALTER TABLE memory_embeddings DROP CONSTRAINT IF EXISTS memory_embeddings_space_fk")
    op.execute("ALTER TABLE memory_embeddings DROP CONSTRAINT IF EXISTS memory_embeddings_dim_matches_vector")
    op.execute("ALTER TABLE memory_embeddings DROP CONSTRAINT IF EXISTS memory_embeddings_space_is_embedder")
    op.execute(f"ALTER TABLE memory_embeddings ALTER COLUMN embedding TYPE vector({VECTOR_DIM})")
    op.execute(f"ALTER TABLE memory_embeddings ADD CONSTRAINT memory_embeddings_dim_check CHECK (dim = {VECTOR_DIM})")
    op.execute("ALTER TABLE memory_embeddings DROP COLUMN IF EXISTS space_id")
    op.execute("DROP TABLE IF EXISTS memory_embedding_spaces")
