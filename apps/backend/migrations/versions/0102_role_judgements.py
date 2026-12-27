"""Mission 45 (sandbox, pre-T00): what a person says about a role, and more pieces only with room for them. Additive.

* ``role_judgements`` (TR08-04): a named person outside the making of the roles judged the good and the bad example of a role and
  whether the role does what it should. The row keeps the wording it is about (``example_sha256``) and where the person's own words are
  kept. Append-only: a new judgement names the one before it. The rows belong to the tenant of the platform operator and are written
  only with the platform-admin claim. Nothing is seeded, and nothing reads a row to switch a role on.
* ``role_evaluations`` (TR08-04): what somebody of the team says about the work of a role, for one brand, for the whole client or for the
  platform; for a brand also about one run. It is feedback, never the judgement above. Words about a run reach the next pieces only over
  the approved learning, like every other feedback.
* ``published_reviews.next_step`` knows ``more`` (TR13-06). The application accepts it only while the measured work leaves room.

Downgrade: refused while a judgement, an evaluation or a look back with this step, exists (nothing is deleted).

Revision ID: 0102_role_judgements
Revises: 0107_provider_plans
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0102_role_judgements"
down_revision = "0107_provider_plans"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
T, E = "role_judgements", "role_evaluations"
MINE = "tenant_id = current_setting('app.tenant_id', true)"
HERE = "brand_id IS NULL OR brand_id = current_setting('app.brand_id', true)"
STEPS = "'go_on', 'compare', 'change', 'stop', 'wait'"

DDL = f"""
CREATE TABLE {T} (
  judgement_id uuid PRIMARY KEY,
  seq bigint GENERATED ALWAYS AS IDENTITY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  role_id text NOT NULL CHECK (role_id ~ '^A[0-9]{{2}}$'),
  example_sha256 text NOT NULL CHECK (example_sha256 ~ '^[0-9a-f]{{64}}$'),
  good_is_right boolean NOT NULL,
  bad_is_wrong boolean NOT NULL,
  verdict text NOT NULL CHECK (verdict IN ('fits', 'with_changes', 'does_not_fit')),
  finding text NOT NULL CHECK (length(btrim(finding)) BETWEEN 10 AND 2000),
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  evidence_ref text NOT NULL CHECK (length(btrim(evidence_ref)) BETWEEN 5 AND 300),
  independent boolean NOT NULL CHECK (independent),
  recorded_by text NOT NULL CHECK (length(btrim(recorded_by)) BETWEEN 1 AND 200),
  replaces uuid NULL REFERENCES {T}(judgement_id),
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX {T}_first_once ON {T} (tenant_id, role_id) WHERE replaces IS NULL;
CREATE UNIQUE INDEX {T}_replaced_once ON {T} (replaces) WHERE replaces IS NOT NULL;
CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {T} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {T} FORCE ROW LEVEL SECURITY;
CREATE POLICY {T}_read ON {T} FOR SELECT USING ({MINE});
CREATE POLICY {T}_insert ON {T} FOR INSERT WITH CHECK ({MINE} AND current_setting('app.platform_admin', true) = 'on');
GRANT SELECT, INSERT ON {T} TO {APP_ROLE};

CREATE TABLE {E} (
  evaluation_id uuid PRIMARY KEY,
  seq bigint GENERATED ALWAYS AS IDENTITY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  scope text NOT NULL CHECK (scope IN ('brand', 'client', 'platform')),
  role_id text NOT NULL CHECK (role_id ~ '^A[0-9]{{2}}$'),
  example_sha256 text NOT NULL CHECK (example_sha256 ~ '^[0-9a-f]{{64}}$'),
  execution_id uuid NULL,
  outcome text NOT NULL CHECK (outcome IN ('like_good', 'like_bad', 'unclear')),
  note text NOT NULL CHECK (length(btrim(note)) BETWEEN 5 AND 1000),
  practice boolean NOT NULL,
  given_by text NOT NULL CHECK (length(btrim(given_by)) BETWEEN 1 AND 200),
  given_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((scope = 'brand') = (brand_id IS NOT NULL)),
  CHECK (execution_id IS NULL OR scope = 'brand'),
  FOREIGN KEY (execution_id, tenant_id, brand_id) REFERENCES brain_executions (execution_id, tenant_id, brand_id)
);
CREATE INDEX {E}_role ON {E} (tenant_id, brand_id, role_id, seq DESC);
CREATE TRIGGER {E}_append_only BEFORE UPDATE OR DELETE ON {E} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {E}_no_truncate BEFORE TRUNCATE ON {E} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {E} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {E} FORCE ROW LEVEL SECURITY;
CREATE POLICY {E}_scope ON {E} USING ({MINE} AND ({HERE})) WITH CHECK ({MINE} AND ({HERE}) AND
  (scope = 'platform') = (coalesce(current_setting('app.platform_admin', true), '') = 'on'));
GRANT SELECT, INSERT ON {E} TO {APP_ROLE};
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def _steps(allowed: str) -> None:
    op.execute("ALTER TABLE published_reviews DROP CONSTRAINT published_reviews_next_step_check,"
               f" ADD CONSTRAINT published_reviews_next_step_check CHECK (next_step IN ({allowed}))")


def upgrade() -> None:
    op.execute(DDL)
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'KEEP', 'belongs to the platform, not to a client'),"
           f" ('{E}', 'ERASE', 'what the application remembers about the client') ON CONFLICT (table_name) DO NOTHING")
    _steps(f"{STEPS}, 'more'")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    for t in (T, E, "published_reviews"):  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {T}) OR EXISTS (SELECT 1 FROM {E}) OR EXISTS (SELECT 1 FROM published_reviews WHERE next_step = 'more') THEN RAISE"
               " EXCEPTION 'JUDGEMENTS_PRESENT: 0102 cannot be downgraded while such records exist (nothing is deleted)'; END IF; END $$")
    _steps(STEPS)
    op.execute("ALTER TABLE published_reviews FORCE ROW LEVEL SECURITY")
    _rules(f"DELETE FROM privacy_rules WHERE table_name IN ('{T}', '{E}')")
    op.execute(f"DROP TABLE {T}; DROP TABLE {E}")
