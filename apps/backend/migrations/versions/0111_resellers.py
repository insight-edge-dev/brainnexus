"""Mission 45 (CA44-V4C24, own branding for resellers; sandbox, pre-T00). Additive, append-only. Nothing is seeded.

* ``resellers``: a platform administrator records who one is. Where its logo comes from (a client's brand assets) is part of the record.
* ``reseller_looks``: what people of an assigned client see: name, colours, the logo's fingerprint. A new version each time.
* ``reseller_look_records``: what they do not see: sender, source of the logo, who recorded it and why.
* ``reseller_clients``: which client belongs to it, from when until when; ended once. ``reseller_client_notes``: by whom and why.

The rows belong to the tenant of the platform operator. The people of a client read two things only: the assignment of their own client while
it is in force, and the looks of the reseller it names. So neither another client nor another reseller can be read, whatever the application
asks for. An assignment gives a reseller no right to read a client's data: no policy of any other table knows these tables.

Downgrade: refused while a reseller is recorded (nothing is deleted).

Revision ID: 0111_resellers
Revises: 0102_role_judgements
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0111_resellers"
down_revision = "0102_role_judgements"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
ME = "current_setting('app.tenant_id', true)"
MINE = f"tenant_id = {ME}"
ADMIN = "current_setting('app.platform_admin', true) = 'on'"
TODAY = "(clock_timestamp() AT TIME ZONE 'UTC')::date"
WHY = "text NOT NULL CHECK (length(btrim(note)) BETWEEN 10 AND 1000)"
WHO = "text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200)"
COLOUR = "text NULL CHECK ({0} ~ '^#[0-9a-f]{{6}}$')"
READ = {
    "resellers": MINE,
    "reseller_looks": f"{MINE} OR EXISTS (SELECT 1 FROM reseller_clients c WHERE c.reseller_id = reseller_looks.reseller_id"
                      f" AND c.client_tenant_id = {ME})",
    "reseller_look_records": MINE,
    "reseller_clients": f"{MINE} OR (client_tenant_id = {ME} AND ended_at IS NULL AND starts_on <= {TODAY}"
                        f" AND (ends_on IS NULL OR ends_on >= {TODAY}))",
    "reseller_client_notes": MINE,
}

DDL = f"""
CREATE TABLE resellers (
  reseller_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  seq bigint GENERATED ALWAYS AS IDENTITY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 2 AND 120),
  home_tenant_id text NULL REFERENCES tenants(tenant_id) CHECK (home_tenant_id <> tenant_id),
  note {WHY},
  actor_id {WHO},
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (reseller_id, tenant_id)
);
CREATE UNIQUE INDEX resellers_one_name ON resellers (tenant_id, lower(btrim(name)));
CREATE TABLE reseller_looks (
  reseller_id uuid NOT NULL,
  version integer NOT NULL CHECK (version >= 1),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  shown_name text NOT NULL CHECK (length(btrim(shown_name)) BETWEEN 2 AND 40),
  button_colour {COLOUR.format('button_colour')},
  accent_colour {COLOUR.format('accent_colour')},
  logo_sha256 text NULL CHECK (logo_sha256 ~ '^[0-9a-f]{{64}}$'),
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (reseller_id, version),
  UNIQUE (reseller_id, version, tenant_id),
  FOREIGN KEY (reseller_id, tenant_id) REFERENCES resellers (reseller_id, tenant_id)
);
CREATE TABLE reseller_look_records (
  reseller_id uuid NOT NULL,
  version integer NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  sender_name text NULL CHECK (length(btrim(sender_name)) BETWEEN 2 AND 80),
  sender_address text NULL CHECK (length(sender_address) <= 254 AND sender_address ~ '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'),
  home_brand_id text NULL,
  reference_id uuid NULL,
  note {WHY},
  actor_id {WHO},
  PRIMARY KEY (reseller_id, version),
  FOREIGN KEY (reseller_id, version, tenant_id) REFERENCES reseller_looks (reseller_id, version, tenant_id),
  CHECK ((home_brand_id IS NULL) = (reference_id IS NULL))
);
CREATE TABLE reseller_clients (
  assignment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  seq bigint GENERATED ALWAYS AS IDENTITY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  client_tenant_id text NOT NULL REFERENCES tenants(tenant_id) CHECK (client_tenant_id <> tenant_id),
  reseller_id uuid NOT NULL,
  starts_on date NOT NULL,
  ends_on date NULL CHECK (ends_on >= starts_on),
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  ended_at timestamptz NULL,
  UNIQUE (assignment_id, tenant_id),
  FOREIGN KEY (reseller_id, tenant_id) REFERENCES resellers (reseller_id, tenant_id)
);
CREATE INDEX reseller_clients_of ON reseller_clients (client_tenant_id) WHERE ended_at IS NULL;
CREATE TABLE reseller_client_notes (
  assignment_id uuid NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  event text NOT NULL CHECK (event IN ('assigned', 'ended')),
  note {WHY},
  actor_id {WHO},
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (assignment_id, event),
  FOREIGN KEY (assignment_id, tenant_id) REFERENCES reseller_clients (assignment_id, tenant_id)
);

-- a client has one reseller at a time; an assignment changes only once, when it is ended
CREATE FUNCTION reseller_client_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF OLD.ended_at IS NOT NULL OR NEW.ended_at IS NULL OR to_jsonb(NEW) - 'ended_at' IS DISTINCT FROM to_jsonb(OLD) - 'ended_at' THEN
      RAISE EXCEPTION 'an assignment is only ended, and only once' USING ERRCODE = 'check_violation';
    END IF;
    NEW.ended_at := clock_timestamp();
    RETURN NEW;
  END IF;
  PERFORM pg_advisory_xact_lock(hashtext('reseller-clients'));
  IF NEW.ended_at IS NOT NULL THEN
    RAISE EXCEPTION 'a new assignment is not ended' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM reseller_clients c WHERE c.client_tenant_id = NEW.client_tenant_id AND c.ended_at IS NULL
             AND daterange(c.starts_on, c.ends_on, '[]') && daterange(NEW.starts_on, NEW.ends_on, '[]')) THEN
    RAISE EXCEPTION 'this client has a reseller in that time' USING ERRCODE = 'unique_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER reseller_clients_rules BEFORE INSERT OR UPDATE ON reseller_clients FOR EACH ROW EXECUTE FUNCTION reseller_client_rules();
CREATE TRIGGER reseller_clients_no_delete BEFORE DELETE ON reseller_clients FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
""" + "".join(f"""
CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY {t}_read ON {t} FOR SELECT USING ({read});
CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({MINE} AND {ADMIN});
GRANT SELECT, INSERT ON {t} TO {APP_ROLE};
""" + ("" if t == "reseller_clients" else f"""
CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
""") for t, read in READ.items()) + f"""
CREATE POLICY reseller_clients_end ON reseller_clients FOR UPDATE USING ({MINE} AND {ADMIN}) WITH CHECK ({MINE} AND {ADMIN});
GRANT UPDATE (ended_at) ON reseller_clients TO {APP_ROLE};
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(
        f"('{t}', 'KEEP', 'belongs to the platform, not to a client')" for t in READ) + " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    op.execute("ALTER TABLE resellers NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM resellers) THEN RAISE EXCEPTION"
               " 'RESELLERS_PRESENT: 0111 cannot be downgraded while such records exist (nothing is deleted)'; END IF; END $$")
    _rules("DELETE FROM privacy_rules WHERE table_name IN (" + ", ".join(f"'{t}'" for t in READ) + ")")
    op.execute("DROP POLICY reseller_looks_read ON reseller_looks")  # it names the table of the assignments
    op.execute("DROP TABLE reseller_client_notes, reseller_clients, reseller_look_records, reseller_looks, resellers")
    op.execute("DROP FUNCTION reseller_client_rules()")
