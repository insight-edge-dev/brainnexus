"""Mission 45 lane PUBLISHING (PROPOSED, sandbox, pre-T00; C127): the way through the registered pages within one visit. Additive.

* ``visit_pages``: which registered page a visit opened as its first, second, … one. The page is stored without a query or a mark, the
  time as its hour in UTC, and at most twenty pages of a visit. The visit is the random code of the page; nothing about a person and
  nothing that joins two visits. Append-only. A deletion of the client's data takes it along (``privacy_rules``).
* ``counted_pages``: the same without the visits that asked not to be measured (0098). Whoever shows or counts pages reads this view. It
  works with the rights of whoever asks (``security_invoker``).

Downgrade: refused while a page is recorded, because the table is its only record.

Revision ID: 0100_visit_pages
Revises: 0099_asset_property
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0100_visit_pages"
down_revision = "0099_asset_property"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
T = "visit_pages"
OWN = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"
PAGE = r"CHECK (length({c}) <= 500 AND {c} ~ '^https://[^/?#@\s]+(/[^?#\s]*)?$')"
SQL = f"""
CREATE TABLE {T} (
  page_event_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  journey text NOT NULL CHECK (length(journey) BETWEEN 3 AND 60),
  journey_entry_id uuid NOT NULL,
  visit text NOT NULL CHECK (visit ~ '^[A-Za-z0-9_-]{{8,64}}$'),
  step smallint NOT NULL CHECK (step BETWEEN 1 AND 20),
  landing text NOT NULL {PAGE.format(c='landing')},
  page text NOT NULL {PAGE.format(c='page')},
  opened_hour timestamptz NOT NULL CHECK (opened_hour AT TIME ZONE 'UTC' = date_trunc('hour', opened_hour AT TIME ZONE 'UTC')),
  consent_entry text NOT NULL CHECK (length(consent_entry) BETWEEN 1 AND 64),
  synthetic boolean NOT NULL,
  provider text NOT NULL,
  account_name text NOT NULL,
  report_key text NOT NULL CHECK (length(report_key) BETWEEN 1 AND 200),
  recorded_by text NOT NULL CHECK (length(recorded_by) BETWEEN 1 AND 200),
  body_sha256 text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{{64}}$'),
  UNIQUE (tenant_id, brand_id, journey, visit, step),
  UNIQUE (provider, account_name, report_key)
);
CREATE INDEX {T}_time ON {T} (tenant_id, brand_id, opened_hour);
CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_brand_of_tenant BEFORE INSERT ON {T} FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant();
ALTER TABLE {T} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {T} FORCE ROW LEVEL SECURITY;
CREATE POLICY {T}_brand ON {T} USING ({OWN}) WITH CHECK ({OWN});
GRANT SELECT, INSERT ON {T} TO {APP_ROLE};
CREATE VIEW counted_pages WITH (security_invoker = true) AS
  SELECT p.* FROM {T} p WHERE NOT EXISTS (SELECT 1 FROM visit_opt_outs o WHERE o.tenant_id = p.tenant_id AND o.brand_id = p.brand_id
    AND o.journey = p.journey AND o.visit = p.visit);
GRANT SELECT ON counted_pages TO {APP_ROLE};
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again in the same transaction (as in 0081)."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(SQL)
    op.execute("SELECT apply_access_scope()")
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'ERASE', 'registered pages opened within one visit') ON CONFLICT DO NOTHING")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute(f"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM {T}) THEN
    RAISE EXCEPTION 'VISIT_PAGES_PRESENT: 0100 cannot be downgraded while a page of a visit is recorded';
  END IF;
END $$""")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{T}'")
    op.execute("DROP VIEW counted_pages")
    op.execute(f"DROP TABLE {T}")
