"""Mission 46 (T07, PLAN-08; sandbox, pre-T00): one approved record for each connector. Additive.

``connector_records``: what a connector may do (read, send), which data that is, the terms of the other side with their address and the day
somebody read them, and until when it may run. ``record``: one administrator states it. ``review``: another one approves or refuses it.
``stop``: everything recorded before it ends at once. Append-only; the rows belong to the platform operator. ``privacy_rules``: KEEP.

Downgrade: refused while records exist.

Revision ID: 0117_connector_records
Revises: 0113_page_looks
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0117_connector_records"
down_revision = "0113_page_looks"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
MINE = "(tenant_id = current_setting('app.tenant_id', true))"
T = "connector_records"

DDL = f"""
CREATE TABLE {T} (
  seq bigserial PRIMARY KEY,
  record_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  connector_id text NOT NULL CHECK (connector_id ~ '^[a-z][a-z0-9_]{{2,63}}$'),
  kind text NOT NULL CHECK (kind IN ('record', 'review', 'stop')),
  may text[] NULL CHECK (may <@ ARRAY['read', 'send'] AND cardinality(may) BETWEEN 1 AND 2),
  what text NULL CHECK (length(btrim(what)) BETWEEN 10 AND 500),
  terms_url text NULL CHECK (terms_url ~ '^https://' AND length(terms_url) <= 500),
  terms_read_on date NULL,
  terms text NULL CHECK (length(btrim(terms)) BETWEEN 10 AND 1000),
  until date NULL,
  of_record uuid NULL REFERENCES {T}(record_id),
  outcome text NULL CHECK (outcome IN ('APPROVED', 'REFUSED')),
  reason text NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  recorded_by text NOT NULL CHECK (length(btrim(recorded_by)) BETWEEN 1 AND 200),
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (CASE WHEN kind = 'record' THEN num_nulls(may, what, terms_url, terms_read_on, terms, until) = 0
         ELSE num_nonnulls(may, what, terms_url, terms_read_on, terms, until) = 0 END),
  CHECK (CASE WHEN kind = 'review' THEN num_nulls(of_record, outcome) = 0 ELSE num_nonnulls(of_record, outcome) = 0 END),
  CHECK ((kind = 'record') = (reason IS NULL)),
  CHECK (until IS NULL OR until - terms_read_on BETWEEN 0 AND 400)
);
CREATE INDEX {T}_newest ON {T} (tenant_id, connector_id, seq DESC);
CREATE UNIQUE INDEX {T}_one_review ON {T} (of_record) WHERE kind = 'review';

CREATE FUNCTION {T}_second() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r record;
BEGIN
  IF NEW.kind <> 'review' THEN RETURN NEW; END IF;
  SELECT * INTO r FROM {T} WHERE record_id = NEW.of_record AND tenant_id = NEW.tenant_id AND connector_id = NEW.connector_id AND kind = 'record';
  IF NOT FOUND OR EXISTS (SELECT 1 FROM {T} WHERE tenant_id = NEW.tenant_id AND connector_id = NEW.connector_id AND kind = 'stop' AND seq > r.seq) THEN
    RAISE EXCEPTION 'CONNECTOR_RECORD: there is no such record that waits';
  END IF;
  IF r.recorded_by = NEW.recorded_by THEN
    RAISE EXCEPTION 'CONNECTOR_RECORD: whoever recorded it can never decide about it';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {T}_second BEFORE INSERT ON {T} FOR EACH ROW EXECUTE FUNCTION {T}_second();
CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: only a migration writes there, and the owner is bound again at once (as 0107)."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'KEEP', 'belongs to the platform, not to a client')")
    op.execute(f"ALTER TABLE {T} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {T} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {T}_read ON {T} FOR SELECT USING ({MINE})")
    op.execute(f"CREATE POLICY {T}_insert ON {T} FOR INSERT WITH CHECK ({MINE})")
    op.execute(f"GRANT SELECT, INSERT ON {T} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE {T}_seq_seq TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute(f"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM {T}) THEN
    RAISE EXCEPTION 'CONNECTOR_RECORDS_PRESENT: 0117 cannot be downgraded while records exist (nothing is deleted)';
  END IF;
END $$""")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{T}'")
    op.execute(f"DROP TABLE {T}")
    op.execute(f"DROP FUNCTION {T}_second()")
