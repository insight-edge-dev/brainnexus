"""Mission 45 (PROPOSED, beyond RC4 where it names a rule; sandbox, pre-T00): what the money of the platform still needed. Additive.

* ``price_decisions``: a second named person approves or refuses a new price of a credit, new terms of a plan, a supplier's rate, an
  exchange rate or a shared cost with its split. Without an approval the entry does not count. Whoever entered it can never decide.
  Entries of before keep their state: ``needs_second`` is false for them and true for every later one.
* ``shared_costs.replaces`` may be used again after a refusal: at most one correction of an entry waits or counts.
* Taxes and payment fees of a supplier stand beside its price, never in it: ``usage_invoice_entries.charge``, ``shared_costs.tax_micro``
  and ``fee_micro``, ``usage_rate_cards.taxes`` and ``fees`` (whether the rate has them in it). NULL: nobody said. No rate of a tax is assumed.
* ``shared_costs.purpose``: for operation or for growth; the two reports are separate. NULL: nobody said.
* ``brand_credit_limits``: how many of the client's credits one brand may use in a calendar month (India). The newest version counts; NULL:
  no limit of its own. The reservation of credits asks it under the lock of the client's wallet.

Downgrade: refused while a decision, a limit, an entry that needed a second person or a stated tax exists (it would count unseen).

Revision ID: 0089_second_person
Revises: 0086_publishing_facts
"""

import os

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0089_second_person"
down_revision = "0086_publishing_facts"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OPERATOR = os.environ.get("BN_PLATFORM_OPERATOR_TENANT", "platform-operator").replace("'", "''")
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
ENTRIES = ("credit_price_versions", "plan_terms", "usage_rate_cards", "usage_fx_records", "shared_costs")
NEW = ("price_decisions", "brand_credit_limits")
STATED = "NULL CHECK ({} IN ('NOT_INCLUDED', 'INCLUDED', 'NOT_KNOWN'))"
KEPT = "accounts: credits, documents, orders and what they cost"  # the group of 0065

DDL = f"""
CREATE TABLE price_decisions (
  decision_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  kind text NOT NULL CHECK (kind IN ('CREDIT_PRICE', 'PLAN_TERMS', 'SUPPLIER_RATE', 'EXCHANGE_RATE', 'SHARED_COST')),
  ref text NOT NULL CHECK (length(ref) BETWEEN 1 AND 200),
  outcome text NOT NULL CHECK (outcome IN ('APPROVED', 'REFUSED')),
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  decided_by text NOT NULL CHECK (length(btrim(decided_by)) BETWEEN 1 AND 128),
  decided_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, kind, ref)
);
CREATE FUNCTION price_decisions_second() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE author text; needed boolean;
BEGIN
  CASE NEW.kind
    WHEN 'CREDIT_PRICE' THEN SELECT recorded_by, needs_second INTO author, needed FROM credit_price_versions
      WHERE tenant_id = NEW.tenant_id AND version::text = NEW.ref;
    WHEN 'PLAN_TERMS' THEN SELECT recorded_by, needs_second INTO author, needed FROM plan_terms
      WHERE tenant_id = NEW.tenant_id AND plan_id || ':' || version = NEW.ref;
    WHEN 'SUPPLIER_RATE' THEN SELECT recorded_by, needs_second INTO author, needed FROM usage_rate_cards
      WHERE tenant_id = NEW.tenant_id AND provider_id || ':' || meter || ':' || version = NEW.ref;
    WHEN 'EXCHANGE_RATE' THEN SELECT recorded_by, needs_second INTO author, needed FROM usage_fx_records
      WHERE tenant_id = NEW.tenant_id AND fx_id = NEW.ref;
    WHEN 'SHARED_COST' THEN SELECT recorded_by, needs_second INTO author, needed FROM shared_costs
      WHERE tenant_id = NEW.tenant_id AND cost_id::text = NEW.ref;
  END CASE;
  IF author IS NULL OR NOT needed THEN
    RAISE EXCEPTION 'PRICE_DECISION: there is no such entry that waits for a second person';
  END IF;
  IF author = NEW.decided_by THEN
    RAISE EXCEPTION 'PRICE_DECISION: whoever entered it can never decide about it';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER price_decisions_second BEFORE INSERT ON price_decisions FOR EACH ROW EXECUTE FUNCTION price_decisions_second();

ALTER TABLE shared_costs DROP CONSTRAINT shared_costs_replaces_key;
CREATE INDEX shared_costs_replaces ON shared_costs (replaces) WHERE replaces IS NOT NULL;
CREATE FUNCTION shared_costs_one_correction() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.replaces IS NOT NULL THEN
    PERFORM pg_advisory_xact_lock(hashtext('shared-cost-correction:' || NEW.replaces));
    IF EXISTS (SELECT 1 FROM shared_costs c WHERE c.replaces = NEW.replaces AND NOT EXISTS (SELECT 1 FROM price_decisions d
        WHERE d.tenant_id = c.tenant_id AND d.kind = 'SHARED_COST' AND d.ref = c.cost_id::text AND d.outcome = 'REFUSED')) THEN
      RAISE EXCEPTION 'SHARED_COST: this cost has a correction already that waits or counts';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER shared_costs_one_correction BEFORE INSERT ON shared_costs FOR EACH ROW EXECUTE FUNCTION shared_costs_one_correction();

ALTER TABLE shared_costs ADD COLUMN tax_micro bigint NULL CHECK (tax_micro >= 0), ADD COLUMN fee_micro bigint NULL CHECK (fee_micro >= 0),
  ADD COLUMN purpose text NULL CHECK (purpose IN ('OPERATION', 'GROWTH'));
ALTER TABLE usage_rate_cards ADD COLUMN taxes text {STATED.format('taxes')}, ADD COLUMN fees text {STATED.format('fees')};
ALTER TABLE usage_invoice_entries ADD COLUMN charge text NULL CHECK (charge IN ('PRICE', 'TAX', 'PAYMENT_FEE'));

CREATE TABLE brand_credit_limits (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  version integer NOT NULL CHECK (version >= 1),
  month_microcredits bigint NULL CHECK (month_microcredits >= 0),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  changed_by text NOT NULL CHECK (length(changed_by) BETWEEN 1 AND 128),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, brand_id, version)
);
CREATE TRIGGER brand_credit_limits_brand_of_tenant BEFORE INSERT ON brand_credit_limits
  FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant();
CREATE INDEX credit_reservations_brand_month ON credit_reservations (tenant_id, used_by_brand_id, created_at) WHERE used_by_brand_id IS NOT NULL;
"""


def _rules(sql: str) -> None:
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    for t in ENTRIES:  # false for what is there, true from now on
        op.execute(f"ALTER TABLE {t} ADD COLUMN needs_second boolean NOT NULL DEFAULT false")
        op.execute(f"ALTER TABLE {t} ALTER COLUMN needs_second SET DEFAULT true")
    op.execute(DDL)
    for t in NEW:
        op.execute(f"CREATE TRIGGER {t}_keep BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({TENANT})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute(f"CREATE POLICY price_decisions_insert ON price_decisions FOR INSERT WITH CHECK ({TENANT} AND"
               " current_setting('app.platform_admin', true) = 'on')")
    op.execute(f"CREATE POLICY brand_credit_limits_insert ON brand_credit_limits FOR INSERT WITH CHECK ({TENANT})")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(f"('{t}', 'KEEP', '{KEPT}')" for t in NEW)
           + " ON CONFLICT DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    guarded = (*NEW, *ENTRIES, "usage_invoice_entries")
    for t in guarded:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    checks = [f"EXISTS (SELECT 1 FROM {t})" for t in NEW]
    checks += [f"EXISTS (SELECT 1 FROM {t} WHERE needs_second AND tenant_id = '{OPERATOR}')" for t in ENTRIES]
    checks += ["EXISTS (SELECT 1 FROM usage_invoice_entries WHERE charge IS NOT NULL)"]
    op.execute("DO $$ BEGIN IF " + " OR ".join(checks) + " THEN RAISE EXCEPTION 'SECOND_PERSON_RECORDS_PRESENT: 0089 cannot be downgraded"
               " while such records exist (nothing is deleted)'; END IF; END $$")
    for t in (*ENTRIES, "usage_invoice_entries"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    _rules("DELETE FROM privacy_rules WHERE table_name IN ('price_decisions', 'brand_credit_limits')")
    op.execute("DROP INDEX credit_reservations_brand_month")
    op.execute("DROP TRIGGER shared_costs_one_correction ON shared_costs; DROP FUNCTION shared_costs_one_correction();"
               " DROP INDEX shared_costs_replaces; ALTER TABLE shared_costs ADD CONSTRAINT shared_costs_replaces_key UNIQUE (replaces),"
               " DROP COLUMN tax_micro, DROP COLUMN fee_micro, DROP COLUMN purpose;"
               " ALTER TABLE usage_rate_cards DROP COLUMN taxes, DROP COLUMN fees; ALTER TABLE usage_invoice_entries DROP COLUMN charge")
    op.execute("DROP TABLE price_decisions; DROP FUNCTION price_decisions_second(); DROP TABLE brand_credit_limits")
    for t in ENTRIES:
        op.execute(f"ALTER TABLE {t} DROP COLUMN needs_second")
