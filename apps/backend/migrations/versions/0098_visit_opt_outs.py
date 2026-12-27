"""Mission 45 lane PUBLISHING (PROPOSED, sandbox, pre-T00; C126): one visit asks not to be measured. Additive.

* ``visit_opt_outs``: the code of a visit whose reader said no, reported by the page or recorded by a person. Append-only and once per
  visit. It holds nothing about a person: the code is the random one the page made for the visit. A deletion of the client's data takes
  it along (``privacy_rules``).
* ``counted_visits``: ``visit_events`` without the events of those visits. Everything that shows or counts visits reads this view; the
  table itself is read only where an event is stored. The view works with the rights of whoever asks (``security_invoker``), so the walls
  between clients and brands are those of the two tables.

Downgrade: refused while an opt-out is recorded, because the visit would be counted again.

Revision ID: 0098_visit_opt_outs
Revises: 0097_trial_hold
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0098_visit_opt_outs"
down_revision = "0097_trial_hold"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
T = "visit_opt_outs"
OWN = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"
SQL = f"""
CREATE TABLE {T} (
  opt_out_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  journey text NOT NULL CHECK (length(journey) BETWEEN 3 AND 60),
  visit text NOT NULL CHECK (visit ~ '^[A-Za-z0-9_-]{{8,64}}$'),
  recorded_via text NOT NULL CHECK (recorded_via IN ('callback', 'person')),
  provider text NOT NULL,
  account_name text NOT NULL,
  report_key text NOT NULL CHECK (length(report_key) BETWEEN 1 AND 200),
  occurred_at timestamptz NOT NULL,
  recorded_by text NOT NULL CHECK (length(recorded_by) BETWEEN 1 AND 200),
  evidence_ref text NULL CHECK (length(evidence_ref) BETWEEN 3 AND 300),
  body_sha256 text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{{64}}$'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, brand_id, journey, visit),
  UNIQUE (provider, account_name, report_key),
  CHECK ((recorded_via = 'person') = (evidence_ref IS NOT NULL))
);
CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_brand_of_tenant BEFORE INSERT ON {T} FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant();
ALTER TABLE {T} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {T} FORCE ROW LEVEL SECURITY;
CREATE POLICY {T}_brand ON {T} USING ({OWN}) WITH CHECK ({OWN});
GRANT SELECT, INSERT ON {T} TO {APP_ROLE};
CREATE VIEW counted_visits WITH (security_invoker = true) AS
  SELECT e.* FROM visit_events e WHERE NOT EXISTS (SELECT 1 FROM {T} o WHERE o.tenant_id = e.tenant_id AND o.brand_id = e.brand_id
    AND o.journey = e.journey AND o.visit = e.visit);
GRANT SELECT ON counted_visits TO {APP_ROLE};
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again in the same transaction (as in 0081)."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(SQL)
    op.execute("SELECT apply_access_scope()")
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'ERASE', 'visits that asked not to be measured') ON CONFLICT DO NOTHING")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute(f"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM {T}) THEN
    RAISE EXCEPTION 'VISIT_OPT_OUTS_PRESENT: 0098 cannot be downgraded while a visit asked not to be measured';
  END IF;
END $$""")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{T}'")
    op.execute("DROP VIEW counted_visits")
    op.execute(f"DROP TABLE {T}")
