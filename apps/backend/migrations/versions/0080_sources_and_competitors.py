"""Mission 45 lane KNOWLEDGE (operator-approved beyond RC4; sandbox, pre-T00): sources a person can set, guides of a subject
area, and what people see at competitors. Additive.

* ``knowledge_sources``: how far a source is trusted (its items carry it) and after how many days without an update its
  knowledge counts as out of date (empty: three times its refresh time, as before).
* ``knowledge_entries.purpose`` and the same column on the items: ``facts`` (may support a statement), ``guide`` (the
  rules of a subject area: always given to every step, never quoted as a fact), ``competitors`` (what was learned about
  others: context for a plan, never a statement in a piece).
* ``competitor_notes``: one thing a person saw at a competitor (``observed``, with its evidence) or concluded from such
  notes (``concluded``, naming them). A note is never changed: it is withdrawn, with who and why.

Downgrade: refused while notes, guides or studies exist (a study would become a fact that a piece may state).

Revision ID: 0080_sources_and_competitors
Revises: 0079_knowledge_feed
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0080_sources_and_competitors"
down_revision = "0079_knowledge_feed"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWN = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"
ITEMS = ("client_intelligence_items", "shared_knowledge_items")
ASPECTS = ("themes", "formats", "frequency", "hooks", "titles", "thumbnails", "composition", "structure", "education", "positioning",
           "calls_to_action", "engagement", "gaps", "differentiation")

NOTES = f"""
CREATE TABLE competitor_notes (
  note_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  competitor_id uuid NOT NULL,
  kind text NOT NULL CHECK (kind IN ('observed', 'concluded')),
  aspect text NOT NULL CHECK (aspect IN ({", ".join(f"'{a}'" for a in ASPECTS)})),
  body text NOT NULL CHECK (length(btrim(body)) BETWEEN 3 AND 2000),
  evidence_url text NULL CHECK (length(evidence_url) <= 2048),
  entry_id uuid NULL,
  metric text NULL CHECK (length(btrim(metric)) BETWEEN 1 AND 80),
  metric_value numeric NULL,
  observed_on date NULL,
  based_on uuid[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(based_on) <= 20),
  certainty text NULL CHECK (certainty IN ('low', 'medium', 'high')),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'withdrawn')),
  withdrawn_by text NULL,
  withdrawn_at timestamptz NULL,
  withdrawn_reason text NULL CHECK (length(withdrawn_reason) <= 500),
  synthetic boolean NOT NULL DEFAULT false,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (competitor_id, tenant_id, brand_id) REFERENCES competitors (competitor_id, tenant_id, brand_id),
  FOREIGN KEY (entry_id, tenant_id) REFERENCES knowledge_entries (entry_id, tenant_id),
  CONSTRAINT competitor_notes_evidence CHECK (kind <> 'observed' OR (observed_on IS NOT NULL
      AND (evidence_url IS NOT NULL OR entry_id IS NOT NULL) AND cardinality(based_on) = 0 AND certainty IS NULL)),
  CONSTRAINT competitor_notes_basis CHECK (kind <> 'concluded' OR (cardinality(based_on) >= 1 AND certainty IS NOT NULL
      AND metric IS NULL)),
  CONSTRAINT competitor_notes_metric CHECK ((metric IS NULL) = (metric_value IS NULL)),
  CONSTRAINT competitor_notes_end CHECK ((status = 'withdrawn') = (withdrawn_by IS NOT NULL AND withdrawn_at IS NOT NULL))
);
CREATE INDEX idx_competitor_notes_list ON competitor_notes (tenant_id, brand_id, competitor_id, created_at DESC);

CREATE FUNCTION competitor_notes_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND OLD.status = 'active' AND NEW.status = 'withdrawn'
     AND to_jsonb(NEW) - ARRAY['status', 'withdrawn_by', 'withdrawn_at', 'withdrawn_reason']
       = to_jsonb(OLD) - ARRAY['status', 'withdrawn_by', 'withdrawn_at', 'withdrawn_reason'] THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'a note about a competitor is not changed: withdraw it and write a new one' USING ERRCODE = 'P0001';
END $$;
CREATE TRIGGER competitor_notes_kept BEFORE UPDATE OR DELETE ON competitor_notes
  FOR EACH ROW EXECUTE FUNCTION competitor_notes_guard();
CREATE TRIGGER competitor_notes_brand_of_tenant BEFORE INSERT ON competitor_notes
  FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant();
CREATE TRIGGER competitor_notes_no_truncate BEFORE TRUNCATE ON competitor_notes
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""


def upgrade() -> None:
    op.execute("ALTER TABLE knowledge_sources"
               " ADD COLUMN trust text NOT NULL DEFAULT 'normal' CHECK (trust IN ('high', 'normal', 'low')),"
               " ADD COLUMN fresh_for_days integer NULL CHECK (fresh_for_days BETWEEN 1 AND 3650)")
    for t in ("knowledge_entries", *ITEMS):
        op.execute(f"ALTER TABLE {t} ADD COLUMN purpose text NOT NULL DEFAULT 'facts'"
                   " CHECK (purpose IN ('facts', 'guide', 'competitors'))")
    op.execute(NOTES)
    op.execute("ALTER TABLE competitor_notes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE competitor_notes FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY competitor_notes_brand ON competitor_notes USING ({OWN}) WITH CHECK ({OWN})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON competitor_notes TO {APP_ROLE}")
    op.execute("DO $$ BEGIN IF to_regprocedure('apply_access_scope()') IS NOT NULL THEN PERFORM apply_access_scope(); END IF; END $$")


def downgrade() -> None:
    for t in ("competitor_notes", "knowledge_entries"):  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM competitor_notes) OR EXISTS (SELECT 1 FROM knowledge_entries WHERE purpose <> 'facts') THEN
    RAISE EXCEPTION 'COMPETITOR_NOTES_PRESENT: 0080 cannot be downgraded while notes, guides or studies exist';
  END IF;
END $$""")
    op.execute("ALTER TABLE knowledge_entries FORCE ROW LEVEL SECURITY")
    op.execute("DROP TABLE competitor_notes")
    op.execute("DROP FUNCTION competitor_notes_guard()")
    for t in (*ITEMS, "knowledge_entries"):
        op.execute(f"ALTER TABLE {t} DROP COLUMN purpose")
    op.execute("ALTER TABLE knowledge_sources DROP COLUMN fresh_for_days, DROP COLUMN trust")
