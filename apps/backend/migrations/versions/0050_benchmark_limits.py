"""Mission 44 (operator OP-11/OP-16, beyond RC4; sandbox, pre-T00): benchmark limits, client choices, request origins.

``provider_activation_records`` (0019) refused any billing approval above 5,000,000 microcredits (USD 5). The owner's
planning ceilings for the content benchmark are USD 15 for each provider, so the same CHECK now allows 15,000,000. It
approves nothing: a named, independent billing approver still records every limit, and each other rule of the table
(human only, seven days at most, limits inside each other) is written again unchanged.

``client_provider_choices``: what a client chose among the options the Super Admin allows (``provider_selection``); one
row per client or brand, seen and written only inside that client. A choice outside the allowed options has no effect.
``provider_request_links``: append-only; which execution, brief and need ordered a provider request, why that provider
and model were chosen, and which stored asset came back.

Downgrade: refused while a record above the old ceiling, a client choice or a request link exists (nothing is deleted).

Revision ID: 0050_benchmark_limits
Revises: 0049_provider_selection
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0050_benchmark_limits"
down_revision = "0049_provider_selection"
branch_labels = None
depends_on = None

TABLE = "provider_activation_records"
NAME = f"{TABLE}_billing_limits"
APP_ROLE = load_settings().db.app_role
CHOICES, LINKS = "client_provider_choices", "provider_request_links"
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
BRAND = "coalesce(current_setting('app.brand_id', true), '')"
# a brand's transaction reads its client's own row and its own brand's; it writes only its own brand's
SEES = f"{TENANT} AND ({BRAND} = '' OR brand_id IS NULL OR brand_id = {BRAND})"
WRITES = f"{TENANT} AND ({BRAND} = '' OR brand_id = {BRAND})"
LINKED = f"{TENANT} AND brand_id = {BRAND}"

DDL = f"""
CREATE TABLE {CHOICES} (
  choice_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  choice jsonb NOT NULL CHECK (jsonb_typeof(choice) = 'object'),
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  updated_by text NOT NULL CHECK (length(updated_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX {CHOICES}_one ON {CHOICES} (tenant_id, coalesce(brand_id, ''));
CREATE TABLE {LINKS} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  request_key text NOT NULL CHECK (length(request_key) BETWEEN 8 AND 200),
  kind text NOT NULL CHECK (kind IN ('ORDERED', 'STORED')),
  provider_id text NOT NULL CHECK (provider_id ~ '^[a-z][a-z0-9_-]{{0,63}}$'),
  execution_id text NOT NULL DEFAULT '' CHECK (length(execution_id) <= 128),
  brief_id text NOT NULL CHECK (length(brief_id) BETWEEN 1 AND 64),
  need_id text NOT NULL CHECK (length(need_id) BETWEEN 1 AND 64),
  role text NOT NULL CHECK (role ~ '^[a-z][a-z_]{{1,39}}$'),
  route jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(route) = 'object'),
  asset_sha256 text NULL CHECK (asset_sha256 ~ '^[0-9a-f]{{64}}$'),
  ordered_by text NOT NULL CHECK (length(ordered_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((kind = 'STORED') = (asset_sha256 IS NOT NULL)),
  UNIQUE (tenant_id, brand_id, request_key, kind, execution_id, brief_id, need_id)
);
CREATE INDEX {LINKS}_execution ON {LINKS} (tenant_id, brand_id, execution_id, seq);
CREATE INDEX {LINKS}_asset ON {LINKS} (tenant_id, brand_id, asset_sha256) WHERE asset_sha256 IS NOT NULL;
CREATE FUNCTION {CHOICES}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.choice_id, NEW.tenant_id, NEW.brand_id, NEW.created_at)
     IS DISTINCT FROM (OLD.choice_id, OLD.tenant_id, OLD.brand_id, OLD.created_at) THEN
    RAISE EXCEPTION 'the scope of a choice does not change' USING ERRCODE = 'check_violation';
  END IF;
  NEW.version := OLD.version + 1;
  NEW.updated_at := clock_timestamp();
  RETURN NEW;
END $$;
"""


def _replace(maximum: int) -> None:
    """The CHECK of 0019 has a generated name: found by its text, and exactly one must match."""
    op.execute(f"""
DO $$
DECLARE names text[];
BEGIN
  SELECT array_agg(conname) INTO names FROM pg_constraint
   WHERE conrelid = '{TABLE}'::regclass AND contype = 'c'
     AND pg_get_constraintdef(oid) LIKE '%BILLING_APPROVE%' AND pg_get_constraintdef(oid) LIKE '%max_microcredits <=%';
  IF names IS NULL OR array_length(names, 1) <> 1 THEN
    RAISE EXCEPTION '{TABLE}: expected one billing limit check, found %', coalesce(array_length(names, 1), 0);
  END IF;
  EXECUTE format('ALTER TABLE {TABLE} DROP CONSTRAINT %I', names[1]);
END $$""")
    op.execute(f"""
ALTER TABLE {TABLE} ADD CONSTRAINT {NAME} CHECK (kind <> 'BILLING_APPROVE' OR (
  max_microcredits IS NOT NULL AND max_microcredits <= {maximum}
  AND per_request_max_microcredits IS NOT NULL AND per_run_max_microcredits IS NOT NULL
  AND daily_max_microcredits IS NOT NULL AND usd_per_microcredit IS NOT NULL
  AND per_request_max_microcredits <= per_run_max_microcredits
  AND per_run_max_microcredits <= max_microcredits AND daily_max_microcredits <= max_microcredits
  AND operator_actor_id IS NOT NULL))""")


def upgrade() -> None:
    _replace(15_000_000)
    op.execute(DDL)
    for t in (CHOICES, LINKS):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT"
                   " EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE POLICY {CHOICES}_read ON {CHOICES} FOR SELECT USING ({SEES})")
    op.execute(f"CREATE POLICY {CHOICES}_insert ON {CHOICES} FOR INSERT WITH CHECK ({WRITES})")
    op.execute(f"CREATE POLICY {CHOICES}_update ON {CHOICES} FOR UPDATE USING ({WRITES}) WITH CHECK ({WRITES})")
    op.execute(f"CREATE TRIGGER {CHOICES}_brand_of_tenant BEFORE INSERT ON {CHOICES} FOR EACH ROW"
               " EXECUTE FUNCTION m41ld_brand_of_tenant()")
    op.execute(f"CREATE TRIGGER {CHOICES}_guard BEFORE UPDATE ON {CHOICES} FOR EACH ROW"
               f" EXECUTE FUNCTION {CHOICES}_guard()")
    op.execute(f"CREATE TRIGGER {CHOICES}_no_delete BEFORE DELETE ON {CHOICES} FOR EACH ROW"
               " EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE POLICY {LINKS}_brand ON {LINKS} USING ({LINKED}) WITH CHECK ({LINKED})")
    op.execute(f"CREATE TRIGGER {LINKS}_append_only BEFORE UPDATE OR DELETE ON {LINKS} FOR EACH ROW"
               " EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {CHOICES} TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON {LINKS} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE {LINKS}_seq_seq TO {APP_ROLE}")


def downgrade() -> None:
    for t in (CHOICES, LINKS):  # the owner must see every row for the guard query
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM {CHOICES}) OR EXISTS (SELECT 1 FROM {LINKS}) THEN
    RAISE EXCEPTION 'downgrade refused: client choices or provider request links exist (nothing is deleted)';
  END IF;
  IF EXISTS (SELECT 1 FROM {TABLE} WHERE kind = 'BILLING_APPROVE' AND max_microcredits > 5000000) THEN
    RAISE EXCEPTION 'downgrade refused: a billing approval above 5,000,000 microcredits is recorded';
  END IF;
END $$""")
    op.execute(f"DROP TABLE {LINKS}")
    op.execute(f"DROP TABLE {CHOICES}")
    op.execute(f"DROP FUNCTION {CHOICES}_guard()")
    _replace(5_000_000)
