"""Mission 45 (TR13-06; sandbox, pre-T00): what a person wrote 7 and 30 days after a piece went out. Additive.

``published_reviews``: one look back per publication, number of days and version. It keeps the figures, the starting figures and the
limits as they stood when it was written; a correction is the next version, nothing is changed or deleted. A review never belongs to
a piece that was not published, and it says itself whether the publication was practice.

Downgrade: refused while a review exists.

Revision ID: 0095_published_reviews
Revises: 0088_prompt_trials_and_calendars
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0095_published_reviews"
down_revision = "0088_prompt_trials_and_calendars"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"

DDL = """
CREATE TABLE published_reviews (
  review_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  job_id uuid NOT NULL REFERENCES publication_jobs(job_id),
  days integer NOT NULL CHECK (days IN (7, 30)),
  version integer NOT NULL CHECK (version >= 1),
  synthetic boolean NOT NULL,
  figures jsonb NOT NULL CHECK (jsonb_typeof(figures) = 'object'),
  limits text[] NOT NULL CHECK (cardinality(limits) >= 1),
  finding text NOT NULL CHECK (length(btrim(finding)) BETWEEN 10 AND 1000),
  next_step text NOT NULL CHECK (next_step IN ('go_on', 'compare', 'change', 'stop', 'wait')),
  next_text text NOT NULL CHECK (length(btrim(next_text)) BETWEEN 5 AND 500),
  person text NOT NULL CHECK (length(person) BETWEEN 1 AND 200),
  do_by date NOT NULL,
  written_by text NOT NULL CHECK (length(written_by) BETWEEN 1 AND 200),
  written_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, job_id, days, version)
);
CREATE INDEX published_reviews_brand ON published_reviews (tenant_id, brand_id, written_at DESC);
CREATE FUNCTION published_review_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM publication_jobs j WHERE j.job_id = NEW.job_id AND j.tenant_id = NEW.tenant_id AND j.brand_id = NEW.brand_id
      AND j.state = 'PUBLISHED' AND j.receipt IS NOT NULL AND j.synthetic = NEW.synthetic) THEN
    RAISE EXCEPTION 'a look back belongs to a confirmed publication of this brand' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER published_reviews_rules BEFORE INSERT ON published_reviews FOR EACH ROW EXECUTE FUNCTION published_review_rules();
CREATE TRIGGER published_reviews_append_only BEFORE UPDATE OR DELETE ON published_reviews FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER published_reviews_no_truncate BEFORE TRUNCATE ON published_reviews FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE published_reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE published_reviews FORCE ROW LEVEL SECURITY;
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    op.execute(f"CREATE POLICY published_reviews_brand ON published_reviews USING ({BRAND}) WITH CHECK ({BRAND})")
    op.execute(f"GRANT SELECT, INSERT ON published_reviews TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES ('published_reviews', 'ERASE', 'what people wrote about published pieces')"
           " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    op.execute("ALTER TABLE published_reviews NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM published_reviews) THEN RAISE EXCEPTION 'REVIEWS_PRESENT: 0095 cannot be downgraded while a"
               " look back is recorded (nothing is deleted)'; END IF; END $$")
    _rules("DELETE FROM privacy_rules WHERE table_name = 'published_reviews'")
    op.execute("DROP TABLE published_reviews; DROP FUNCTION published_review_rules()")
