"""Consent, destination-verification and platform link-rule registries (sandbox, pre-T00, batch 7 lane E).
Additive.

* ``registry_entries``: one row per human RECORD or REVOKE of a (registry, subject_key) in one brand. The history is
  the table itself: append-only (SELECT, INSERT grant only + ``forbid_mutation`` triggers).
* ``registry_reviews``: at most one independent decision (APPROVED / REJECTED) per RECORD entry, append-only. A
  trigger refuses a review by the entry's author (R16-02), a review of a REVOKE, a scope mismatch and a synthetic
  mismatch.
* Every table is brand-scoped with the same FORCE RLS predicate as ``memory_items``.
* A non-synthetic row needs a human author / reviewer (CHECK). Synthetic fixture rows say ``synthetic = true`` and
  are never inserted automatically; resolution ignores them (deny by default).

Revision ID: 0014_registries
Revises: 0012_memory_embeddings
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0014_registries"
down_revision = "0012_memory_embeddings"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND_PRED = ("tenant_id = current_setting('app.tenant_id', true)"
              " AND brand_id = current_setting('app.brand_id', true)")

DDL = r"""
CREATE TABLE registry_entries (
  entry_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  registry text NOT NULL CHECK (registry IN ('consent','destination','link_rule')),
  subject_key text NOT NULL CHECK (length(subject_key) BETWEEN 1 AND 500),
  action text NOT NULL CHECK (action IN ('RECORD','REVOKE')),
  value jsonb NOT NULL DEFAULT '{}'::jsonb,
  note text NULL CHECK (note IS NULL OR length(note) <= 1000),
  author_id text NOT NULL,
  author_role text NOT NULL,
  author_human boolean NOT NULL,
  synthetic boolean NOT NULL,
  entry_sha256 text NOT NULL CHECK (entry_sha256 ~ '^[0-9a-f]{64}$'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (author_human OR synthetic)
);
CREATE INDEX registry_entries_subject_idx ON registry_entries (tenant_id, brand_id, registry, subject_key,
                                                               created_at);

CREATE TABLE registry_reviews (
  review_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  entry_id uuid NOT NULL UNIQUE REFERENCES registry_entries(entry_id),
  decision text NOT NULL CHECK (decision IN ('APPROVED','REJECTED')),
  reviewer_id text NOT NULL,
  reviewer_role text NOT NULL,
  reviewer_human boolean NOT NULL,
  synthetic boolean NOT NULL,
  note text NULL CHECK (note IS NULL OR length(note) <= 1000),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (reviewer_human OR synthetic)
);

CREATE FUNCTION registry_reviews_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE e record;
BEGIN
  SELECT author_id, action, tenant_id, brand_id, synthetic INTO e FROM registry_entries
   WHERE entry_id = NEW.entry_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'registry entry % not found', NEW.entry_id;
  END IF;
  IF e.author_id = NEW.reviewer_id THEN
    RAISE EXCEPTION 'SELF_REVIEW: the author of a registry entry cannot review it';
  END IF;
  IF e.action <> 'RECORD' THEN
    RAISE EXCEPTION 'only a RECORD entry is reviewed (a REVOKE applies at once)';
  END IF;
  IF e.tenant_id <> NEW.tenant_id OR e.brand_id <> NEW.brand_id THEN
    RAISE EXCEPTION 'registry review scope mismatch';
  END IF;
  IF e.synthetic <> NEW.synthetic THEN
    RAISE EXCEPTION 'registry review synthetic flag must match its entry';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER registry_reviews_guard BEFORE INSERT ON registry_reviews
  FOR EACH ROW EXECUTE FUNCTION registry_reviews_guard();
"""

TABLES = ["registry_entries", "registry_reviews"]


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t}"
                   " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}"
                   " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS registry_reviews")
    op.execute("DROP TABLE IF EXISTS registry_entries")
    op.execute("DROP FUNCTION IF EXISTS registry_reviews_guard()")
