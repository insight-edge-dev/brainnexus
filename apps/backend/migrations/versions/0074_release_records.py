"""Mission 45 (sandbox, pre-T00): who is responsible for a release, what they decided, and its one trial. Additive.

``release_records``    three named people, one exact place (client, brand, property, platform), an end date, and the state of the
                       trial with one brand (canary). ``release_events`` its append-only history.
``release_decisions``  the two checks (T19 on the test server, T47 independent), each bound to the build it was made for and to the
                       digest of its evidence. Append-only: a newer decision counts, an older one stays readable.

A client's own checks may read the rows about its own places, so that a publication on a server can ask for its release.
Downgrade: refused while records exist (nothing is deleted).

Revision ID: 0074_release_records
Revises: 0069_guardian
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0074_release_records"
down_revision = "0069_guardian"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
MINE = "(tenant_id = current_setting('app.tenant_id', true))"
READ = "(tenant_id = current_setting('app.tenant_id', true) OR scope_tenant = current_setting('app.tenant_id', true))"
WHO = "text NOT NULL CHECK (length(btrim({c})) BETWEEN 1 AND 128)"


def _who(c: str) -> str:
    return f"{c} " + WHO.format(c=c)


DDL = f"""
CREATE TABLE release_records (
  release_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 5 AND 160),
  {_who('scope_tenant')} REFERENCES tenants(tenant_id),
  {_who('scope_brand')},
  {_who('scope_property')},
  platform text NOT NULL CHECK (platform IN ('youtube', 'whatsapp', 'facebook', 'instagram', 'linkedin', 'x', 'telegram')),
  {_who('builder')},
  {_who('qa')},
  {_who('human')},
  expires_at timestamptz NOT NULL,
  state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'canary', 'passed', 'rolled_back', 'withdrawn')),
  manifest_sha256 text NULL CHECK (manifest_sha256 ~ '^[0-9a-f]{{64}}$'),   -- the build of the trial
  {_who('created_by')},
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  started_at timestamptz NULL,
  ended_at timestamptz NULL,
  CHECK (lower(builder) <> lower(qa) AND lower(builder) <> lower(human) AND lower(qa) <> lower(human)),
  CHECK (expires_at > created_at),
  CHECK (state NOT IN ('canary', 'passed', 'rolled_back') OR (started_at IS NOT NULL AND manifest_sha256 IS NOT NULL)),
  CHECK ((state IN ('passed', 'rolled_back', 'withdrawn')) = (ended_at IS NOT NULL)),
  UNIQUE (tenant_id, release_id)
);
CREATE UNIQUE INDEX release_records_one_canary ON release_records (tenant_id) WHERE state = 'canary';
CREATE INDEX release_records_scope ON release_records (scope_tenant, scope_brand, state);

CREATE TABLE release_decisions (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  scope_tenant text NOT NULL,
  release_id uuid NOT NULL,
  gate text NOT NULL CHECK (gate IN ('T19', 'T47')),
  decision text NOT NULL CHECK (decision IN ('GO', 'HOLD')),
  manifest_sha256 text NOT NULL CHECK (manifest_sha256 ~ '^[0-9a-f]{{64}}$'),
  evidence_sha256 text NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{{64}}$'),
  evidence_name text NOT NULL CHECK (length(btrim(evidence_name)) BETWEEN 3 AND 300),
  intent text NOT NULL CHECK (length(btrim(intent)) BETWEEN 5 AND 1000),
  {_who('decided_by')},
  decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (tenant_id, release_id) REFERENCES release_records (tenant_id, release_id),
  UNIQUE (tenant_id, release_id, evidence_sha256)   -- a proof is used once: not again, and not for the other check
);
CREATE INDEX release_decisions_last ON release_decisions (tenant_id, release_id, gate, seq DESC);

CREATE TABLE release_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  release_id uuid NOT NULL,
  event text NOT NULL CHECK (event IN ('recorded', 'decided', 'canary_started', 'observed', 'canary_passed', 'rolled_back', 'withdrawn')),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  {_who('actor')},
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (tenant_id, release_id) REFERENCES release_records (tenant_id, release_id)
);
CREATE INDEX release_events_release ON release_events (tenant_id, release_id, seq);

CREATE FUNCTION release_records_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state IN ('passed', 'rolled_back', 'withdrawn') THEN RAISE EXCEPTION 'a finished release never changes'; END IF;
  IF NOT ((OLD.state = 'open' AND NEW.state IN ('canary', 'withdrawn')) OR (OLD.state = 'canary' AND NEW.state IN ('passed', 'rolled_back')))
    THEN RAISE EXCEPTION 'a release does not go from % to %', OLD.state, NEW.state; END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION release_decisions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r release_records;
BEGIN
  SELECT * INTO r FROM release_records WHERE tenant_id = NEW.tenant_id AND release_id = NEW.release_id;
  -- only the person named for this check decides it
  IF NEW.decided_by <> (CASE NEW.gate WHEN 'T19' THEN r.qa ELSE r.human END) THEN
    RAISE EXCEPTION 'this check belongs to another person'; END IF;
  IF NEW.scope_tenant <> r.scope_tenant OR r.state <> 'open' THEN RAISE EXCEPTION 'this release takes no decision'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER release_records_guard BEFORE UPDATE ON release_records FOR EACH ROW EXECUTE FUNCTION release_records_guard();
CREATE TRIGGER release_decisions_guard BEFORE INSERT ON release_decisions FOR EACH ROW EXECUTE FUNCTION release_decisions_guard();
"""
TABLES = ("release_records", "release_decisions", "release_events")


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({MINE if t == 'release_events' else READ})")
        op.execute(f"CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({MINE})")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    for t in ("release_decisions", "release_events"):
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")
    op.execute(f"CREATE POLICY release_records_change ON release_records FOR UPDATE USING ({MINE}) WITH CHECK ({MINE})")
    op.execute(f"GRANT UPDATE (state, manifest_sha256, started_at, ended_at) ON release_records TO {APP_ROLE}")
    op.execute("CREATE TRIGGER release_records_no_delete BEFORE DELETE ON release_records FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute(f"""
    DO $$
    BEGIN
      IF {" OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in TABLES)} THEN
        RAISE EXCEPTION 'RELEASE_RECORDS_PRESENT: 0074 cannot be downgraded while records exist (nothing is deleted)';
      END IF;
    END $$;
    """)
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
    op.execute("DROP FUNCTION release_records_guard()")
    op.execute("DROP FUNCTION release_decisions_guard()")
