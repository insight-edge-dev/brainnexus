"""Mission 44 (operator OP-11/OP-16, beyond RC4; sandbox, pre-T00): benchmark limits, client choices, request origins.

``provider_activation_records`` (0019) refused any billing approval above 5,000,000 microcredits (USD 5). The owner's
planning ceilings for the content benchmark are USD 15 for each provider, so the same CHECK now allows 15,000,000. It
approves nothing: a named, independent billing approver still records every limit, and each other rule of the table
(human only, seven days at most, limits inside each other) is written again unchanged.

``client_provider_choices``: what a client chose among the options the Super Admin allows (``provider_selection``); one
row per client or brand, seen and written only inside that client. A choice outside the allowed options has no effect.
``provider_request_links``: append-only; which execution, brief and need ordered a provider request, why that provider
and model were chosen, and which stored asset came back.

Development testing mode (owner direction of 2026-12-25, PROPOSED ADR-0072): paid tests on a local installation, for
clients marked as internal test clients, on the owner's word alone. The rules live here, so no application code can pass
them: ``development_authorizations`` (append-only, a named owner at a terminal, at most seven days),
``development_ledger`` (written only by the functions below; every development order of the whole installation, so a new
authorization never resets the money: USD 15 per provider, USD 45 together, reserved and unclear amounts included) and
``development_shutdowns`` (one shutdown ends every authorization recorded before it). An unclear charge and a cost above
the reserved amount write the shutdown by trigger, in the same transaction. Staging and production are not touched: they
keep the independent billing approver, the separate operator and the GO.

Downgrade: refused while a record above the old ceiling, a client choice, a request link or a development record exists
(nothing is deleted).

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
OWNER_ROLE = load_settings().db.owner_role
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

AUTHS, LEDGER, STOPS, INTERNAL = ("development_authorizations", "development_ledger", "development_shutdowns",
                                  "internal_test_clients")
PROVIDER_CAP, TOTAL_CAP, STORAGE_CAP = 15_000_000, 45_000_000, 2_000_000_000
# The synthetic clients this repository itself creates (seed_sandbox, demo_clients). Nobody can mark a client over the API.
SYNTHETIC_CLIENTS = ("tenant-synthetic-1", "tenant-synthetic-2", "demo-forex", "demo-bakery", "demo-fitness")
SAFE = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
# Limits and stops count for the whole installation. Every client sees its own rows only; these functions see all rows
# (owner-only policy, switched on inside the function) and return sums or refusal codes, never another client's rows.
ON, OFF = (f"PERFORM set_config('app.development_total', '{x}', true);" for x in ("on", ""))
DEV_DDL = f"""
CREATE TABLE {INTERNAL} (
  tenant_id text PRIMARY KEY REFERENCES tenants(tenant_id),
  marked_by text NOT NULL CHECK (length(marked_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE SEQUENCE development_order_seq;
CREATE TABLE {AUTHS} (
  seq bigint PRIMARY KEY DEFAULT nextval('development_order_seq'),
  authorization_id uuid NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL CHECK (provider_id IN ('openai', 'elevenlabs', 'heygen', 'cloudinary')),
  kind text NOT NULL CHECK (kind IN ('AUTHORIZE', 'REVOKE')),
  environment text NOT NULL CHECK (environment = 'development'),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 128),
  human_name text NOT NULL CHECK (length(human_name) BETWEEN 1 AND 120),
  human_role text NOT NULL CHECK (length(human_role) BETWEEN 1 AND 64),
  human boolean NOT NULL,
  attestation text NULL,
  operator_actor_id text NULL CHECK (length(operator_actor_id) BETWEEN 1 AND 128),
  operator_name text NULL CHECK (length(operator_name) BETWEEN 1 AND 120),
  allowed_models text[] NOT NULL DEFAULT '{{}}',
  config_sha256 text NULL CHECK (config_sha256 ~ '^[0-9a-f]{{64}}$'),
  rate_verification text NULL,
  max_microcredits bigint NULL,
  per_request_max_microcredits bigint NULL,
  per_run_max_microcredits bigint NULL,
  daily_max_microcredits bigint NULL,
  max_requests integer NULL,
  max_bytes bigint NULL,
  account_facts jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(account_facts) = 'object'),
  evidence_ref text NOT NULL CHECK (length(evidence_ref) BETWEEN 1 AND 300),
  expires_at timestamptz NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT {AUTHS}_by_the_owner CHECK (kind = 'REVOKE' OR coalesce(human AND human_role = 'account_owner'
    AND attestation = 'TTY_TYPED_PHRASE' AND operator_actor_id IS NOT NULL AND operator_name IS NOT NULL
    AND cardinality(allowed_models) > 0 AND config_sha256 IS NOT NULL
    AND rate_verification = 'OWNER_VERIFIED_INDEPENDENT_PENDING', false)),
  CONSTRAINT {AUTHS}_expiry CHECK (kind = 'REVOKE' OR coalesce(expires_at > created_at
    AND expires_at <= created_at + interval '7 days', false)),
  CONSTRAINT {AUTHS}_limits CHECK (kind = 'REVOKE' OR coalesce(max_requests BETWEEN 1 AND 100 AND CASE
    WHEN provider_id = 'cloudinary' THEN max_microcredits = 0 AND per_request_max_microcredits = 0
      AND per_run_max_microcredits = 0 AND daily_max_microcredits = 0 AND max_bytes BETWEEN 1 AND {STORAGE_CAP}
    ELSE max_bytes IS NULL AND per_request_max_microcredits > 0
      AND per_request_max_microcredits <= per_run_max_microcredits AND per_run_max_microcredits <= max_microcredits
      AND daily_max_microcredits > 0 AND daily_max_microcredits <= max_microcredits
      AND max_microcredits <= {PROVIDER_CAP} END, false))
);
CREATE INDEX {AUTHS}_latest ON {AUTHS} (tenant_id, provider_id, seq);
CREATE TABLE {STOPS} (
  seq bigint PRIMARY KEY DEFAULT nextval('development_order_seq'),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  code text NOT NULL CHECK (code IN ('CAP_REACHED', 'UNCERTAIN_CHARGE', 'PROVIDER_FAILURES', 'COST_ABOVE_RESERVED',
    'CONFIG_CHANGED', 'ACCOUNT_MISMATCH', 'BENCHMARK_FINISHED', 'STOPPED_BY_PERSON')),
  provider_id text NULL CHECK (provider_id ~ '^[a-z][a-z0-9_-]{{0,63}}$'),
  detail text NOT NULL DEFAULT '' CHECK (length(detail) <= 300),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE {LEDGER} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  authorization_seq bigint NOT NULL REFERENCES {AUTHS}(seq),
  reservation_id uuid NOT NULL,
  provider_id text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('reserve', 'settle', 'release', 'reconcile', 'upload')),
  amount_microcredits bigint NOT NULL CHECK (amount_microcredits >= 0),
  bytes bigint NOT NULL DEFAULT 0 CHECK (bytes >= 0),
  run_key text NOT NULL DEFAULT '' CHECK (length(run_key) <= 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (reservation_id, kind)
);
CREATE INDEX {LEDGER}_authorization ON {LEDGER} (authorization_seq, kind);

-- a marked client that carries client money or a real account is not a test client (any more)
CREATE FUNCTION is_internal_test_client(p_tenant text) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM {INTERNAL} WHERE tenant_id = p_tenant)
     AND NOT EXISTS (SELECT 1 FROM client_entitlements WHERE tenant_id = p_tenant
                      AND (credit_allocation_microcredits > 0 OR spend_limit_microcredits > 0))
     AND NOT EXISTS (SELECT 1 FROM social_accounts WHERE tenant_id = p_tenant AND NOT synthetic)
$$;

-- the last word on every order: a settled or reconciled cost, nothing after a release, else the reserved amount
CREATE FUNCTION development_orders() RETURNS TABLE (provider_id text, authorization_seq bigint, run_key text,
    ordered_at timestamptz, open boolean, amount bigint) LANGUAGE sql STABLE AS $$
  SELECT r.provider_id, r.authorization_seq, r.run_key, r.created_at, x.kind IS NULL,
         CASE WHEN x.kind IS NULL THEN r.amount_microcredits WHEN x.kind = 'release' THEN 0 ELSE x.amount_microcredits END
    FROM {LEDGER} r LEFT JOIN LATERAL (SELECT l.kind, l.amount_microcredits FROM {LEDGER} l
         WHERE l.reservation_id = r.reservation_id AND l.kind <> 'reserve' ORDER BY l.seq DESC LIMIT 1) x ON true
   WHERE r.kind = 'reserve'
$$;

-- what the whole installation has spent and still holds back: one provider, one stage or a period, else everything
CREATE FUNCTION development_used(p_provider text, p_run text, p_since timestamptz, OUT spent bigint, OUT reserved bigint)
  LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  {ON}
  SELECT coalesce(sum(o.amount) FILTER (WHERE NOT o.open), 0), coalesce(sum(o.amount) FILTER (WHERE o.open), 0)
    INTO spent, reserved FROM development_orders() o WHERE (p_provider IS NULL OR o.provider_id = p_provider)
     AND (p_run IS NULL OR o.run_key = p_run) AND (p_since IS NULL OR o.ordered_at >= p_since);
  {OFF}
END $$;
CREATE FUNCTION development_stored_bytes(OUT stored bigint) LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  {ON}
  SELECT coalesce(sum(bytes), 0) INTO stored FROM {LEDGER} WHERE kind = 'upload';
  {OFF}
END $$;
-- a stop ends every authorization before it; its words are shown only to the client it happened in
CREATE FUNCTION development_last_stop(OUT seq bigint, OUT code text, OUT provider_id text, OUT detail text,
    OUT created_at timestamptz) LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  {ON}
  SELECT s.seq, s.code, s.provider_id, CASE WHEN s.tenant_id = current_setting('app.tenant_id', true) THEN s.detail
         ELSE '' END, s.created_at INTO seq, code, provider_id, detail, created_at FROM {STOPS} s ORDER BY s.seq DESC LIMIT 1;
  {OFF}
END $$;

-- every reason why this authorization does not cover an order of p_amount (an upload of p_bytes); empty = it does
CREATE FUNCTION development_problems(p_seq bigint, p_amount bigint, p_run text, p_bytes bigint) RETURNS text[]
  LANGUAGE plpgsql {SAFE} AS $$
DECLARE a {AUTHS}%ROWTYPE; out text[] := '{{}}'; n bigint; used bigint;
BEGIN
  SELECT * INTO a FROM {AUTHS} WHERE seq = p_seq AND kind = 'AUTHORIZE'
     AND tenant_id = current_setting('app.tenant_id', true);
  IF NOT FOUND THEN RETURN ARRAY['DEVELOPMENT_NOT_AUTHORIZED']; END IF;
  {ON}
  IF NOT is_internal_test_client(a.tenant_id) THEN out := out || 'DEVELOPMENT_CLIENT_NOT_INTERNAL'::text; END IF;
  IF EXISTS (SELECT 1 FROM {AUTHS} x WHERE x.tenant_id = a.tenant_id AND x.provider_id = a.provider_id
             AND x.seq > a.seq AND x.kind = 'REVOKE') THEN out := out || 'DEVELOPMENT_REVOKED'::text; END IF;
  IF EXISTS (SELECT 1 FROM {AUTHS} x WHERE x.tenant_id = a.tenant_id AND x.provider_id = a.provider_id
             AND x.seq > a.seq AND x.kind = 'AUTHORIZE') THEN out := out || 'DEVELOPMENT_SUPERSEDED'::text; END IF;
  IF EXISTS (SELECT 1 FROM {STOPS} s WHERE s.seq > a.seq) THEN out := out || 'DEVELOPMENT_STOPPED'::text; END IF;
  IF a.expires_at <= clock_timestamp() THEN out := out || 'DEVELOPMENT_EXPIRED'::text; END IF;
  IF a.provider_id = 'cloudinary' THEN
    SELECT count(*) INTO n FROM {LEDGER} WHERE authorization_seq = a.seq AND kind = 'upload';
    SELECT coalesce(sum(bytes), 0) INTO used FROM {LEDGER} WHERE kind = 'upload';
    IF n >= a.max_requests THEN out := out || 'DEVELOPMENT_REQUESTS_USED'::text; END IF;
    IF used + p_bytes > least(a.max_bytes, {STORAGE_CAP}) THEN out := out || 'DEVELOPMENT_STORAGE_LIMIT'::text; END IF;
    {OFF}
    RETURN out;
  END IF;
  SELECT count(*) INTO n FROM {LEDGER} WHERE authorization_seq = a.seq AND kind = 'reserve';
  IF n >= a.max_requests THEN out := out || 'DEVELOPMENT_REQUESTS_USED'::text; END IF;
  IF p_amount > a.per_request_max_microcredits THEN out := out || 'DEVELOPMENT_REQUEST_LIMIT'::text; END IF;
  SELECT coalesce(sum(o.amount), 0) INTO used FROM development_orders() o
   WHERE o.provider_id = a.provider_id AND o.run_key = p_run;
  IF used + p_amount > a.per_run_max_microcredits THEN out := out || 'DEVELOPMENT_RUN_LIMIT'::text; END IF;
  SELECT coalesce(sum(o.amount), 0) INTO used FROM development_orders() o WHERE o.provider_id = a.provider_id
     AND o.ordered_at >= date_trunc('day', clock_timestamp());
  IF used + p_amount > a.daily_max_microcredits THEN out := out || 'DEVELOPMENT_DAY_LIMIT'::text; END IF;
  SELECT coalesce(sum(o.amount), 0) INTO used FROM development_orders() o WHERE o.provider_id = a.provider_id;
  IF used + p_amount > least(a.max_microcredits, {PROVIDER_CAP}) THEN
    out := out || 'DEVELOPMENT_PROVIDER_LIMIT'::text; END IF;
  SELECT coalesce(sum(o.amount), 0) INTO used FROM development_orders() o;
  IF used + p_amount > {TOTAL_CAP} THEN out := out || 'DEVELOPMENT_TOTAL_LIMIT'::text; END IF;
  {OFF}
  RETURN out;
END $$;

CREATE FUNCTION development_lock() RETURNS void LANGUAGE sql AS $$
  SELECT pg_advisory_xact_lock(hashtext('development-testing')) $$;

-- the only way an order enters the ledger; one at a time in the whole installation. NULL = booked, else the reason
CREATE FUNCTION development_book(p_seq bigint, p_reservation uuid, p_run text) RETURNS text
  LANGUAGE plpgsql {SAFE} AS $$
DECLARE prov text; amount bigint; why text[];
BEGIN
  PERFORM development_lock();
  SELECT r.provider_id, r.amount_microcredits INTO prov, amount FROM spend_reservations r
    JOIN {AUTHS} a ON a.seq = p_seq AND a.tenant_id = r.tenant_id AND a.provider_id = r.provider_id
   WHERE r.reservation_id = p_reservation AND r.tenant_id = current_setting('app.tenant_id', true)
     AND r.state = 'RESERVED' AND NOT r.synthetic AND r.provider_id <> 'cloudinary';
  IF NOT FOUND THEN RETURN 'DEVELOPMENT_NOT_AUTHORIZED'; END IF;
  why := development_problems(p_seq, amount, p_run, 0);
  IF cardinality(why) > 0 THEN RETURN why[1]; END IF;
  INSERT INTO {LEDGER} (tenant_id, authorization_seq, reservation_id, provider_id, kind, amount_microcredits, run_key)
  VALUES (current_setting('app.tenant_id'), p_seq, p_reservation, prov, 'reserve', amount, p_run);
  RETURN NULL;
END $$;

CREATE FUNCTION development_book_upload(p_seq bigint, p_bytes bigint) RETURNS text LANGUAGE plpgsql {SAFE} AS $$
DECLARE why text[];
BEGIN
  PERFORM development_lock();
  IF p_bytes IS NULL OR p_bytes < 0 OR NOT EXISTS (SELECT 1 FROM {AUTHS} WHERE seq = p_seq
      AND provider_id = 'cloudinary' AND tenant_id = current_setting('app.tenant_id', true)) THEN
    RETURN 'DEVELOPMENT_NOT_AUTHORIZED'; END IF;
  why := development_problems(p_seq, 0, '', p_bytes);
  IF cardinality(why) > 0 THEN RETURN why[1]; END IF;
  INSERT INTO {LEDGER} (tenant_id, authorization_seq, reservation_id, provider_id, kind, amount_microcredits, bytes)
  VALUES (current_setting('app.tenant_id'), p_seq, gen_random_uuid(), 'cloudinary', 'upload', 0, p_bytes);
  RETURN NULL;
END $$;

CREATE FUNCTION development_follow_ledger() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE b {LEDGER}%ROWTYPE;
BEGIN
  SELECT * INTO b FROM {LEDGER} WHERE reservation_id = NEW.reservation_id AND kind = 'reserve';
  IF NOT FOUND THEN RETURN NULL; END IF;
  INSERT INTO {LEDGER} (tenant_id, authorization_seq, reservation_id, provider_id, kind, amount_microcredits, run_key)
  VALUES (b.tenant_id, b.authorization_seq, b.reservation_id, b.provider_id, NEW.kind,
          CASE WHEN NEW.kind = 'release' THEN 0 ELSE NEW.amount_microcredits END, b.run_key);
  IF NEW.kind <> 'release' AND NEW.amount_microcredits > b.amount_microcredits THEN
    INSERT INTO {STOPS} (tenant_id, code, provider_id, detail) VALUES (b.tenant_id, 'COST_ABOVE_RESERVED', b.provider_id,
      format('cost %s, reserved %s microcredits', NEW.amount_microcredits, b.amount_microcredits));
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER spend_ledger_development AFTER INSERT ON spend_ledger FOR EACH ROW
  WHEN (NEW.kind <> 'reserve' AND NOT NEW.synthetic) EXECUTE FUNCTION development_follow_ledger();

CREATE FUNCTION development_uncertain() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE prov text;
BEGIN
  SELECT provider_id INTO prov FROM {LEDGER} WHERE reservation_id = NEW.reservation_id AND kind = 'reserve';
  IF FOUND THEN
    INSERT INTO {STOPS} (tenant_id, code, provider_id, detail) VALUES (NEW.tenant_id, 'UNCERTAIN_CHARGE', prov,
      format('%s microcredits stay reserved until they are reconciled', NEW.amount_microcredits));
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER spend_reservations_development AFTER UPDATE OF state ON spend_reservations FOR EACH ROW
  WHEN (NEW.state = 'UNCERTAIN' AND OLD.state IS DISTINCT FROM NEW.state AND NOT NEW.synthetic)
  EXECUTE FUNCTION development_uncertain();

CREATE FUNCTION development_internal_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT is_internal_test_client(NEW.tenant_id) THEN
    RAISE EXCEPTION 'development testing is for internal test clients only' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {AUTHS}_internal_only BEFORE INSERT ON {AUTHS} FOR EACH ROW WHEN (NEW.kind = 'AUTHORIZE')
  EXECUTE FUNCTION development_internal_only();
"""
DEV_TABLES = (INTERNAL, AUTHS, LEDGER, STOPS)
DEV_FUNCS = ("development_used(text, text, timestamptz)", "development_stored_bytes()", "development_last_stop()",
             "development_book(bigint, uuid, text)", "development_book_upload(bigint, bigint)",
             "development_problems(bigint, bigint, text, bigint)", "development_lock()", "is_internal_test_client(text)")


def _development() -> None:
    op.execute(DEV_DDL)
    # The owner role reads no client under forced row security: without this the statement below would mark nobody.
    op.execute("ALTER TABLE tenants NO FORCE ROW LEVEL SECURITY")
    for t in SYNTHETIC_CLIENTS:  # only where they exist: no other client is ever marked by a migration
        op.execute(f"INSERT INTO {INTERNAL} (tenant_id, marked_by) SELECT tenant_id, 'migration 0050' FROM tenants"
                   f" WHERE tenant_id = '{t}'")
    op.execute("ALTER TABLE tenants FORCE ROW LEVEL SECURITY")
    for t in DEV_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW"
                   " EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT"
                   " EXECUTE FUNCTION forbid_mutation()")
    for t in DEV_TABLES:
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT}) WITH CHECK ({TENANT})")
    for t in (LEDGER, STOPS):
        op.execute(f'CREATE POLICY {t}_installation ON {t} FOR SELECT TO "{OWNER_ROLE}"'
                   " USING (current_setting('app.development_total', true) = 'on')")
    op.execute("REVOKE ALL ON FUNCTION development_orders() FROM PUBLIC")  # rows: for the functions above only
    op.execute(f"GRANT SELECT ON {INTERNAL}, {LEDGER} TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON {AUTHS}, {STOPS} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE development_order_seq TO {APP_ROLE}")
    for f in DEV_FUNCS:
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO {APP_ROLE}")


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
    _development()


def downgrade() -> None:
    for t in (CHOICES, LINKS, AUTHS, LEDGER, STOPS):  # the owner must see every row for the guard query
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM {CHOICES}) OR EXISTS (SELECT 1 FROM {LINKS}) THEN
    RAISE EXCEPTION 'downgrade refused: client choices or provider request links exist (nothing is deleted)';
  END IF;
  IF EXISTS (SELECT 1 FROM {AUTHS}) OR EXISTS (SELECT 1 FROM {LEDGER}) OR EXISTS (SELECT 1 FROM {STOPS}) THEN
    RAISE EXCEPTION 'downgrade refused: development testing records exist (nothing is deleted)';
  END IF;
  IF EXISTS (SELECT 1 FROM {TABLE} WHERE kind = 'BILLING_APPROVE' AND max_microcredits > 5000000) THEN
    RAISE EXCEPTION 'downgrade refused: a billing approval above 5,000,000 microcredits is recorded';
  END IF;
END $$""")
    op.execute("DROP TRIGGER spend_ledger_development ON spend_ledger")
    op.execute("DROP TRIGGER spend_reservations_development ON spend_reservations")
    for f in ("development_follow_ledger()", "development_uncertain()", *DEV_FUNCS[:-1], "development_orders()"):
        op.execute(f"DROP FUNCTION {f}")
    for t in (LEDGER, STOPS, AUTHS, INTERNAL):
        op.execute(f"DROP TABLE {t}")
    for f in ("development_internal_only()", DEV_FUNCS[-1]):
        op.execute(f"DROP FUNCTION {f}")
    op.execute("DROP SEQUENCE development_order_seq")
    op.execute(f"DROP TABLE {LINKS}")
    op.execute(f"DROP TABLE {CHOICES}")
    op.execute(f"DROP FUNCTION {CHOICES}_guard()")
    _replace(5_000_000)
