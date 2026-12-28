"""Mission 45 (beyond RC4, PROPOSED; sandbox, pre-T00): further platform administrators, and seen incidents. Additive.

``platform_admin_requests``: a request, made on the server, that one more person becomes platform administrator, and how it
ended. A request gives nothing. The membership is written by ``core.platform_admins`` only when an existing administrator
confirms it in the application, or a second named person confirms it on the server. One open request per person. A request
is closed once and never changed again; nothing is deleted.

``incident_acknowledgements``: a platform administrator saw an incident of the independent watchdog, and why it needs no
action now. Append-only, one per incident. The watchdog's own file is not touched: its incident stays open there.

Both tables belong to the platform operator's tenant and need the platform-admin claim, so no client ever sees a row.
Nothing is seeded.

Downgrade: refused while rows exist (nothing is deleted); otherwise both tables are dropped.

Revision ID: 0063_platform_admins
Revises: 0061_owner_test_budget
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0063_platform_admins"
down_revision = "0061_owner_test_budget"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
REQ, ACK = "platform_admin_requests", "incident_acknowledgements"
MINE = ("(tenant_id = current_setting('app.tenant_id', true) AND"
        " current_setting('app.platform_admin', true) = 'on')")

DDL = f"""
CREATE TABLE {REQ} (
  request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  user_id uuid NOT NULL REFERENCES users(user_id),
  actor_id text NOT NULL CHECK (actor_id ~ '^[A-Za-z0-9_.:-]{{1,128}}$'),
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  requested_by text NOT NULL CHECK (length(btrim(requested_by)) BETWEEN 3 AND 120),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  expires_at timestamptz NOT NULL,
  state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'confirmed', 'refused', 'expired')),
  closed_by text NULL CHECK (length(btrim(closed_by)) BETWEEN 1 AND 128),
  closed_in text NULL CHECK (closed_in IN ('app', 'server')),
  closed_note text NULL CHECK (length(closed_note) <= 500),
  closed_at timestamptz NULL,
  membership_id uuid NULL REFERENCES tenant_memberships(membership_id),
  CHECK (expires_at > requested_at),
  CHECK ((state = 'open') = (closed_at IS NULL)),
  CHECK (state <> 'confirmed' OR (membership_id IS NOT NULL AND closed_by IS NOT NULL AND closed_in IS NOT NULL)),
  -- two people: whoever confirms on the server is neither the person who asked nor the person it is for
  CHECK (NOT (state = 'confirmed' AND closed_in = 'server')
         OR (lower(closed_by) <> lower(requested_by) AND lower(closed_by) <> lower(person_name)))
);
CREATE UNIQUE INDEX {REQ}_one_open ON {REQ} (tenant_id, user_id) WHERE state = 'open';

CREATE FUNCTION {REQ}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state <> 'open' OR NEW.state = 'open' THEN
    RAISE EXCEPTION 'a closed request for platform administration never changes';
  END IF;
  IF (NEW.request_id, NEW.tenant_id, NEW.user_id, NEW.actor_id, NEW.person_name, NEW.requested_by, NEW.reason,
      NEW.requested_at, NEW.expires_at) IS DISTINCT FROM
     (OLD.request_id, OLD.tenant_id, OLD.user_id, OLD.actor_id, OLD.person_name, OLD.requested_by, OLD.reason,
      OLD.requested_at, OLD.expires_at) THEN
    RAISE EXCEPTION 'a request for platform administration can only be closed';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {REQ}_guard BEFORE UPDATE ON {REQ} FOR EACH ROW EXECUTE FUNCTION {REQ}_guard();
CREATE TRIGGER {REQ}_no_delete BEFORE DELETE ON {REQ} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE {ACK} (
  ack_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  incident_id text NOT NULL CHECK (incident_id ~ '^[A-Za-z0-9][A-Za-z0-9_.:/-]{{0,119}}$'),
  service_id text NOT NULL CHECK (length(service_id) BETWEEN 1 AND 120),
  kind text NOT NULL CHECK (kind ~ '^[A-Z][A-Z0-9_]{{0,63}}$'),
  opened_at timestamptz NOT NULL,
  service_recovered boolean NOT NULL,
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  acknowledged_by text NOT NULL CHECK (length(acknowledged_by) BETWEEN 1 AND 128),
  acknowledged_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, incident_id)
);
CREATE TRIGGER {ACK}_append_only BEFORE UPDATE OR DELETE ON {ACK} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in (REQ, ACK):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({MINE})")
        op.execute(f"CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({MINE})")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT"
                   " EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute(f"CREATE POLICY {REQ}_close ON {REQ} FOR UPDATE USING ({MINE}) WITH CHECK ({MINE})")
    op.execute(f"GRANT UPDATE (state, closed_by, closed_in, closed_note, closed_at, membership_id) ON {REQ} TO {APP_ROLE}")


def downgrade() -> None:
    for t in (REQ, ACK):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute(f"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM {REQ}) OR EXISTS (SELECT 1 FROM {ACK}) THEN
        RAISE EXCEPTION 'PLATFORM_ADMIN_RECORDS_PRESENT: 0063 cannot be downgraded while records exist (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute(f"DROP TABLE {ACK}")
    op.execute(f"DROP TABLE {REQ}")
    op.execute(f"DROP FUNCTION {REQ}_guard()")
