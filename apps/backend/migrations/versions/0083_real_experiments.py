"""Mission 45 lane BRAIN (sandbox, pre-T00; PROPOSED beyond RC4). Comparing two versions with published pieces. Additive.

* ``brand_experiments``: the plan, written before anything is published: the question, the one thing that differs, both versions,
  the figure, the window, how many pieces, and the order in which the versions are used (drawn by the system). Never changed.
* ``brand_experiment_events``: approved by another person, stopped, taken over as a proposal. Append-only.
* ``brand_experiment_pieces``: which publication was made with which version. Entered before it is published, once, in the
  drawn order. Results are never stored: they are worked out from the platform's figures when somebody looks.

Downgrade: the tables are dropped.

Revision ID: 0083_real_experiments
Revises: 0082_intelligence_use
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0083_real_experiments"
down_revision = "0082_intelligence_use"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND = ("tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)")
TABLES = ("brand_experiments", "brand_experiment_events", "brand_experiment_pieces")

DDL = """
CREATE TABLE brand_experiments (
  experiment_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  format text NOT NULL CHECK (length(format) BETWEEN 1 AND 40),
  question text NOT NULL CHECK (length(btrim(question)) BETWEEN 10 AND 500),
  variable text NOT NULL CHECK (length(variable) BETWEEN 2 AND 40),
  version_a text NOT NULL CHECK (length(btrim(version_a)) BETWEEN 5 AND 300),
  version_b text NOT NULL CHECK (length(btrim(version_b)) BETWEEN 5 AND 300),
  metric text NOT NULL CHECK (length(metric) BETWEEN 2 AND 64),
  window_days integer NOT NULL CHECK (window_days BETWEEN 1 AND 28),
  pieces_per_version integer NOT NULL CHECK (pieces_per_version BETWEEN 2 AND 200),
  arms text[] NOT NULL CHECK (cardinality(arms) = 2 * pieces_per_version AND arms <@ ARRAY['A', 'B']
    AND cardinality(array_positions(arms, 'A')) = pieces_per_version),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (lower(btrim(version_a)) <> lower(btrim(version_b))),
  UNIQUE (experiment_id, tenant_id, brand_id)
);
CREATE INDEX brand_experiments_brand ON brand_experiments (tenant_id, brand_id, created_at DESC);

CREATE TABLE brand_experiment_events (
  event_id uuid PRIMARY KEY,
  experiment_id uuid NOT NULL,
  tenant_id text NOT NULL,
  brand_id text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('approved', 'stopped', 'promoted')),
  note text NOT NULL CHECK (length(btrim(note)) BETWEEN 3 AND 500),
  detail jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (experiment_id, kind),
  FOREIGN KEY (experiment_id, tenant_id, brand_id) REFERENCES brand_experiments (experiment_id, tenant_id, brand_id)
);

CREATE TABLE brand_experiment_pieces (
  experiment_id uuid NOT NULL,
  place integer NOT NULL CHECK (place >= 1),
  arm text NOT NULL CHECK (arm IN ('A', 'B')),
  tenant_id text NOT NULL,
  brand_id text NOT NULL,
  job_id uuid NOT NULL UNIQUE REFERENCES publication_jobs(job_id),
  attached_by text NOT NULL CHECK (length(attached_by) BETWEEN 1 AND 200),
  attached_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (experiment_id, place),
  FOREIGN KEY (experiment_id, tenant_id, brand_id) REFERENCES brand_experiments (experiment_id, tenant_id, brand_id)
);

-- the drawn order, the approval and "not published yet" hold for every writer, not only for the application
CREATE FUNCTION brand_experiment_piece_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE e brand_experiments%ROWTYPE; j publication_jobs%ROWTYPE;
BEGIN
  SELECT * INTO e FROM brand_experiments WHERE experiment_id = NEW.experiment_id;
  SELECT * INTO j FROM publication_jobs WHERE job_id = NEW.job_id;
  IF e.experiment_id IS NULL OR j.job_id IS NULL OR e.arms[NEW.place] IS DISTINCT FROM NEW.arm
     OR NEW.place <> 1 + (SELECT count(*) FROM brand_experiment_pieces p WHERE p.experiment_id = NEW.experiment_id) THEN
    RAISE EXCEPTION 'a piece takes the next place of the drawn order' USING ERRCODE = 'check_violation';
  END IF;
  IF (j.tenant_id, j.brand_id, j.account_id, j.format) IS DISTINCT FROM (e.tenant_id, e.brand_id, e.account_id, e.format) THEN
    RAISE EXCEPTION 'the piece belongs to another account or format' USING ERRCODE = 'check_violation';
  END IF;
  IF j.platform_ref IS NOT NULL OR j.state NOT IN ('PENDING', 'HELD', 'FAILED_RETRYABLE') THEN
    RAISE EXCEPTION 'a published piece cannot join a comparison' USING ERRCODE = 'check_violation';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM brand_experiment_events v WHERE v.experiment_id = NEW.experiment_id AND v.kind = 'approved')
     OR EXISTS (SELECT 1 FROM brand_experiment_events v WHERE v.experiment_id = NEW.experiment_id AND v.kind <> 'approved') THEN
    RAISE EXCEPTION 'the comparison is not running' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER brand_experiment_pieces_rules BEFORE INSERT ON brand_experiment_pieces FOR EACH ROW
  EXECUTE FUNCTION brand_experiment_piece_rules();

CREATE FUNCTION brand_experiment_second_person() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.kind = 'approved' AND NEW.actor_id = (SELECT created_by FROM brand_experiments WHERE experiment_id = NEW.experiment_id) THEN
    RAISE EXCEPTION 'another person approves the plan' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER brand_experiment_events_second BEFORE INSERT ON brand_experiment_events FOR EACH ROW
  EXECUTE FUNCTION brand_experiment_second_person();
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({BRAND}) WITH CHECK ({BRAND})")
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute("DO $$ BEGIN IF to_regprocedure('apply_access_scope()') IS NOT NULL THEN PERFORM apply_access_scope(); END IF; END $$")


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
    op.execute("DROP FUNCTION brand_experiment_piece_rules()")
    op.execute("DROP FUNCTION brand_experiment_second_person()")
