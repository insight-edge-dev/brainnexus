"""Mission 45 (T43, V4C24, the next parts; sandbox, pre-T00): what a key of another system may do, how much it is used, and signed
messages to another system. Additive.

``interface_keys.may``: what the key opens, chosen when it is made and never changed. Keys from before keep exactly what they had: the list
of pieces.

``interface_key_days``: requests of a key per day, and how many were refused because it asked too often.

``interface_targets``: the list of allowed addresses. A client's administrator asks for one, a named person of the operator allows or
refuses it; the address itself never changes, and a refused or stopped one stays so. No secret is stored: the signing key of a target is
derived.

``interface_messages``: what is sent to a target and how it went. The words of a message never change; a sent one, and one that was given
up, stays so.

Downgrade: refused while a target exists or a key may do more than read the list of pieces.

Revision ID: 0103_interface_messages
Revises: 0096_interface_keys
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0103_interface_messages"
down_revision = "0096_interface_keys"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
TABLES = ("interface_key_days", "interface_targets", "interface_messages")

DDL = """
ALTER TABLE interface_keys ADD COLUMN may text[] NOT NULL DEFAULT ARRAY['pieces'],
  ADD CONSTRAINT interface_keys_may CHECK (cardinality(may) BETWEEN 1 AND 4 AND may <@ ARRAY['pieces', 'results', 'calendar', 'ask']);
CREATE TABLE interface_key_days (
  key_id uuid NOT NULL REFERENCES interface_keys(key_id),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  day date NOT NULL,
  asked integer NOT NULL DEFAULT 0 CHECK (asked >= 0),
  refused integer NOT NULL DEFAULT 0 CHECK (refused >= 0),
  PRIMARY KEY (key_id, day)
);
CREATE TABLE interface_targets (
  target_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 3 AND 80),
  address text NOT NULL CHECK (address ~ '^https://[a-z0-9.-]+(/[^?#[:space:]]*)?$' AND length(address) <= 500),
  state text NOT NULL DEFAULT 'asked' CHECK (state IN ('asked', 'allowed', 'refused', 'stopped')),
  asked_by text NOT NULL CHECK (length(asked_by) BETWEEN 1 AND 128),
  asked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  decided_by text NULL,
  decided_person text NULL CHECK (length(decided_person) BETWEEN 3 AND 120),
  decided_reason text NULL CHECK (length(decided_reason) BETWEEN 5 AND 500),
  decided_at timestamptz NULL,
  stopped_by text NULL,
  stopped_at timestamptz NULL,
  cursor_at timestamptz NULL,
  cursor_id text NOT NULL DEFAULT '',
  CHECK (num_nonnulls(decided_by, decided_person, decided_reason, decided_at) IN (0, 4)),
  CHECK (state NOT IN ('allowed', 'refused') OR decided_at IS NOT NULL),
  CHECK (state <> 'asked' OR decided_at IS NULL),
  CHECK (state <> 'allowed' OR cursor_at IS NOT NULL),
  CHECK ((state = 'stopped') = (stopped_at IS NOT NULL) AND (stopped_at IS NULL) = (stopped_by IS NULL))
);
CREATE INDEX interface_targets_client ON interface_targets (tenant_id, asked_at DESC);
CREATE TABLE interface_messages (
  message_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  target_id uuid NOT NULL REFERENCES interface_targets(target_id),
  body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
  state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'sent', 'given_up')),
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  next_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  last_code text NULL CHECK (length(last_code) BETWEEN 1 AND 64),
  made_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  ended_at timestamptz NULL,
  CHECK ((state = 'waiting') = (ended_at IS NULL))
);
CREATE INDEX interface_messages_target ON interface_messages (tenant_id, target_id, made_at DESC);
CREATE UNIQUE INDEX interface_messages_one_waits ON interface_messages (target_id) WHERE state = 'waiting';
CREATE FUNCTION interface_targets_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.state <> 'asked' THEN RAISE EXCEPTION 'an address starts as a question; another person allows it'; END IF;
    RETURN NEW;
  END IF;
  IF (NEW.target_id, NEW.tenant_id, NEW.brand_id, NEW.name, NEW.address, NEW.asked_by, NEW.asked_at) IS DISTINCT FROM
     (OLD.target_id, OLD.tenant_id, OLD.brand_id, OLD.name, OLD.address, OLD.asked_by, OLD.asked_at) THEN
    RAISE EXCEPTION 'an address never changes; ask for another one';
  END IF;
  IF OLD.state IN ('refused', 'stopped') THEN RAISE EXCEPTION 'a refused or stopped address stays so'; END IF;
  IF OLD.decided_at IS NOT NULL AND (NEW.decided_by, NEW.decided_person, NEW.decided_reason, NEW.decided_at) IS DISTINCT FROM
     (OLD.decided_by, OLD.decided_person, OLD.decided_reason, OLD.decided_at) THEN
    RAISE EXCEPTION 'a decision never changes';
  END IF;
  IF OLD.state = 'allowed' AND NEW.state NOT IN ('allowed', 'stopped') THEN RAISE EXCEPTION 'an allowed address can only be stopped'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER interface_targets_guard BEFORE INSERT OR UPDATE ON interface_targets FOR EACH ROW EXECUTE FUNCTION interface_targets_guard();
CREATE FUNCTION interface_messages_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.message_id, NEW.tenant_id, NEW.target_id, NEW.body, NEW.made_at) IS DISTINCT FROM
     (OLD.message_id, OLD.tenant_id, OLD.target_id, OLD.body, OLD.made_at) THEN
    RAISE EXCEPTION 'the words of a message never change';
  END IF;
  IF OLD.state <> 'waiting' THEN RAISE EXCEPTION 'a message that ended never changes'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER interface_messages_guard BEFORE UPDATE ON interface_messages FOR EACH ROW EXECUTE FUNCTION interface_messages_guard();
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE (asked, refused) ON interface_key_days TO {APP_ROLE}")
    op.execute("GRANT SELECT, INSERT, UPDATE (state, decided_by, decided_person, decided_reason, decided_at, stopped_by, stopped_at, cursor_at, cursor_id)"
               f" ON interface_targets TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, DELETE, UPDATE (state, attempts, next_at, last_code, ended_at) ON interface_messages TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES ('interface_key_days', 'ERASE', 'keys of your other systems'),"
           " ('interface_targets', 'ERASE', 'addresses of your other systems'), ('interface_messages', 'ERASE', 'messages to your other systems')"
           " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    for t in ("interface_keys", *TABLES):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM interface_targets) OR EXISTS (SELECT 1 FROM interface_keys WHERE may <> ARRAY['pieces']) THEN"
               " RAISE EXCEPTION 'TARGETS_PRESENT: 0103 cannot be downgraded while an address or a key with more than the list of pieces is"
               " recorded (nothing is deleted)'; END IF; END $$")
    op.execute("ALTER TABLE interface_keys FORCE ROW LEVEL SECURITY")
    _rules("DELETE FROM privacy_rules WHERE table_name IN ('interface_key_days', 'interface_targets', 'interface_messages')")
    op.execute("DROP TABLE interface_messages; DROP TABLE interface_targets; DROP TABLE interface_key_days;"
               " DROP FUNCTION interface_messages_guard(); DROP FUNCTION interface_targets_guard();"
               " ALTER TABLE interface_keys DROP CONSTRAINT interface_keys_may, DROP COLUMN may")
