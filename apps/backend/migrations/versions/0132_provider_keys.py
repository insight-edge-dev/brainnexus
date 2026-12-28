"""Mission 47 (PROPOSED ADR-0085; sandbox, pre-T00): the Super Admin manages the provider keys in the application. Additive.

``provider_credentials``: append-only, in the operator's scope. ``SET`` a new version of a key, sealed once for each program that needs it, and
for no other: ``sealed`` is {program: {key_id, box}}. The keys of the AI services are for the generation worker, the web backend cannot open them; ``REVOKE`` nothing is ordered with this provider until a new key is set or a person chooses the file again;
``USE_FILE`` the key of the server's settings file counts again. The plain key is in no column.

``provider_credential_checks``: append-only. ``ASK`` a person wants a check; ``RESULT`` what the worker's free question to the provider said;
``FILE`` whether the settings file of the worker holds a key (yes or no).

Destroying: the ciphertext of older versions is emptied by the database itself, in the same transaction, when a key is withdrawn, when the
file is chosen, and when a newer version passed its check. The application role cannot change a row.

Downgrade: refused while a person's record or a check exists (only the worker's note about its settings file goes).

Revision ID: 0132_provider_keys
Revises: 0125_generation_activation
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0132_provider_keys"
down_revision = "0125_generation_activation"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWNER_ROLE = load_settings().db.owner_role
C, K = "provider_credentials", "provider_credential_checks"
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
SAFE = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"

DDL = f"""
CREATE TABLE {C} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL CHECK (provider_id ~ '^[a-z][a-z0-9_]{{1,31}}$'),
  kind text NOT NULL CHECK (kind IN ('SET', 'REVOKE', 'USE_FILE')),
  version integer NULL CHECK (version > 0),
  sealed jsonb NULL CHECK (jsonb_typeof(sealed) = 'object' AND octet_length(sealed::text) <= 40000),
  last4 text NULL CHECK (length(last4) = 4),
  label text NULL CHECK (length(label) BETWEEN 1 AND 120),   -- what is no secret: the project or the number of the app
  reason text NOT NULL DEFAULT '' CHECK (length(reason) <= 300),
  actor_id text NOT NULL CHECK (length(btrim(actor_id)) BETWEEN 1 AND 128),
  user_id text NULL CHECK (length(user_id) BETWEEN 1 AND 128),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  destroyed_at timestamptz NULL,
  UNIQUE (tenant_id, provider_id, version),
  CONSTRAINT {C}_parts CHECK (CASE WHEN kind = 'SET' THEN version IS NOT NULL AND sealed IS NOT NULL
    ELSE num_nonnulls(version, sealed, last4, label, destroyed_at) = 0 END),
  CONSTRAINT {C}_destroyed CHECK (kind <> 'SET' OR (destroyed_at IS NOT NULL) = (sealed = '{{}}'::jsonb))
);
CREATE INDEX {C}_newest ON {C} (tenant_id, provider_id, seq DESC);

CREATE TABLE {K} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL CHECK (provider_id ~ '^[a-z][a-z0-9_]{{1,31}}$'),
  kind text NOT NULL CHECK (kind IN ('ASK', 'RESULT', 'FILE')),
  credential_seq bigint NULL REFERENCES {C}(seq),   -- of a RESULT; empty = the key of the settings file
  ok boolean NULL,
  code text NULL CHECK (code ~ '^[A-Z][A-Z0-9_]{{1,63}}$'),
  facts jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(facts) = 'object' AND octet_length(facts::text) <= 4000),
  actor_id text NOT NULL CHECK (length(btrim(actor_id)) BETWEEN 1 AND 128),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT {K}_parts CHECK (CASE kind WHEN 'ASK' THEN num_nonnulls(credential_seq, ok, code) = 0
    WHEN 'FILE' THEN ok IS NOT NULL AND num_nonnulls(credential_seq, code) = 0 ELSE ok IS NOT NULL AND code IS NOT NULL END)
);
CREATE INDEX {K}_newest ON {K} (tenant_id, provider_id, kind, seq DESC);

-- a version starts complete; its ciphertext ends only through the function below
CREATE FUNCTION {C}_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.destroyed_at IS NOT NULL THEN
      RAISE EXCEPTION 'PROVIDER_KEY_RECORD: a version is stored complete' USING ERRCODE = 'check_violation'; END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('provider_credentials|' || NEW.tenant_id || '|' || NEW.provider_id, 0));
    RETURN NEW;
  END IF;
  IF TG_OP = 'UPDATE' AND OLD.kind = 'SET' AND OLD.destroyed_at IS NULL AND NEW.destroyed_at IS NOT NULL AND NEW.sealed = '{{}}'::jsonb
     AND (to_jsonb(NEW) - 'sealed' - 'destroyed_at') = (to_jsonb(OLD) - 'sealed' - 'destroyed_at') THEN RETURN NEW; END IF;
  RAISE EXCEPTION '{C} is append-only' USING ERRCODE = 'restrict_violation';
END $$;
CREATE TRIGGER {C}_guard BEFORE INSERT OR UPDATE OR DELETE ON {C} FOR EACH ROW EXECUTE FUNCTION {C}_guard();
CREATE TRIGGER {C}_no_truncate BEFORE TRUNCATE ON {C} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION {C}_destroy() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE older_than bigint;
BEGIN
  IF TG_TABLE_NAME = '{C}' THEN
    older_than := CASE WHEN NEW.kind = 'SET' THEN NULL ELSE NEW.seq END;
  ELSIF NEW.kind = 'RESULT' AND NEW.credential_seq IS NOT NULL THEN
    IF NOT EXISTS (SELECT 1 FROM {C} x WHERE x.seq = NEW.credential_seq AND x.tenant_id = NEW.tenant_id AND x.provider_id = NEW.provider_id
                   AND x.kind = 'SET') THEN
      RAISE EXCEPTION 'PROVIDER_KEY_RECORD: this check is about no version of this provider' USING ERRCODE = 'check_violation'; END IF;
    older_than := CASE WHEN NEW.ok THEN NEW.credential_seq END;
  END IF;
  UPDATE {C} x SET sealed = '{{}}'::jsonb, destroyed_at = clock_timestamp()
   WHERE x.tenant_id = NEW.tenant_id AND x.provider_id = NEW.provider_id AND x.kind = 'SET' AND x.destroyed_at IS NULL AND x.seq < older_than;
  RETURN NULL;
END $$;
CREATE TRIGGER {C}_destroy AFTER INSERT ON {C} FOR EACH ROW EXECUTE FUNCTION {C}_destroy();
CREATE TRIGGER {K}_destroy AFTER INSERT ON {K} FOR EACH ROW EXECUTE FUNCTION {C}_destroy();
CREATE TRIGGER {K}_append_only BEFORE UPDATE OR DELETE ON {K} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {K}_no_truncate BEFORE TRUNCATE ON {K} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""
WHAT = {C: "the keys of the providers: versions, who and when; sealed, withdrawn ones are destroyed", K: "checks of the provider keys"}


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    for t in (C, K):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({TENANT})")
        op.execute(f"CREATE POLICY {t}_write ON {t} FOR INSERT WITH CHECK ({TENANT})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")
        _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{t}', 'KEEP', '{WHAT[t]}') ON CONFLICT (table_name) DO NOTHING")
    op.execute(f'CREATE POLICY {C}_destroy ON {C} FOR UPDATE TO "{OWNER_ROLE}" USING ({TENANT}) WITH CHECK ({TENANT})')
    for f in (f"{C}_guard()", f"{C}_destroy()"):
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")


def downgrade() -> None:
    for t in (C, K):  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM {C}) OR EXISTS (SELECT 1 FROM {K} WHERE kind <> 'FILE') THEN
    RAISE EXCEPTION 'PROVIDER_KEYS_PRESENT: 0132 cannot be downgraded while records of provider keys exist (nothing is deleted)'; END IF;
END $$""")
    _rules(f"DELETE FROM privacy_rules WHERE table_name IN ('{C}', '{K}')")
    op.execute(f"DROP TABLE {K}")
    op.execute(f"DROP TABLE {C}")
    op.execute(f"DROP FUNCTION {C}_destroy()")
    op.execute(f"DROP FUNCTION {C}_guard()")
