"""Mission 45 lane ACCESS (C045, G46-11; sandbox, pre-T00): the profile of a channel, and evidence a person adds to a piece they
have taken over. Additive.

* ``channel_profiles``: what a channel says about itself (description, links), which account of the platform is meant, who looks
  after it and who can get it back when access is lost. One person writes a version, another one decides about it; the newest
  approved one counts. The content of a version never changes.
* ``piece_control_events`` also takes ``evidence_added``.

Downgrade: refused while a profile or such an event is recorded.

Revision ID: 0087_channel_profile
Revises: 0084_channel_settings
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0087_channel_profile"
down_revision = "0084_channel_settings"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWN = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"
EVENTS = "'taken', 'edited', 'reassigned', 'handed_back'"
WHO = "text NOT NULL CHECK (length(btrim({0})) BETWEEN 1 AND 128)"

PROFILES = f"""
CREATE TABLE channel_profiles (
  profile_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  version integer NOT NULL CHECK (version >= 1),
  description text NOT NULL CHECK (length(btrim(description)) BETWEEN 10 AND 1000),
  links text[] NOT NULL DEFAULT '{{}}' CHECK (cardinality(links) <= 10),
  platform_identity text NULL CHECK (length(btrim(platform_identity)) BETWEEN 3 AND 200),
  looks_after {WHO.format('looks_after')},
  recovery_owner {WHO.format('recovery_owner')},
  recovery_second {WHO.format('recovery_second')},
  written_by {WHO.format('written_by')},
  written_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  state text NOT NULL DEFAULT 'proposed' CHECK (state IN ('proposed', 'approved', 'refused', 'replaced')),
  decided_by text NULL CHECK (length(btrim(decided_by)) BETWEEN 1 AND 128),
  decided_at timestamptz NULL,
  decision_note text NULL CHECK (length(btrim(decision_note)) BETWEEN 5 AND 500),
  UNIQUE (tenant_id, account_id, version),
  CONSTRAINT channel_profiles_two_recovery_people CHECK (recovery_owner <> recovery_second),
  CONSTRAINT channel_profiles_second_person CHECK (decided_by <> written_by),
  CHECK ((state = 'proposed') = (decided_by IS NULL) AND (decided_by IS NULL) = (decided_at IS NULL)),
  CHECK (state <> 'refused' OR decision_note IS NOT NULL)
);
CREATE UNIQUE INDEX channel_profiles_one_in_force ON channel_profiles (tenant_id, account_id) WHERE state = 'approved';
CREATE UNIQUE INDEX channel_profiles_one_open ON channel_profiles (tenant_id, account_id) WHERE state = 'proposed';

CREATE FUNCTION channel_profiles_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (to_jsonb(NEW) - ARRAY['state', 'decided_by', 'decided_at', 'decision_note'])
     IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['state', 'decided_by', 'decided_at', 'decision_note']) THEN
    RAISE EXCEPTION 'the content of a channel profile never changes' USING ERRCODE = '42501';
  END IF;
  IF NOT (OLD.state = 'proposed' AND NEW.state IN ('approved', 'refused') OR OLD.state = 'approved' AND NEW.state = 'replaced'
          AND (NEW.decided_by, NEW.decided_at, NEW.decision_note) IS NOT DISTINCT FROM (OLD.decided_by, OLD.decided_at, OLD.decision_note)) THEN
    RAISE EXCEPTION 'a decision about a channel profile is taken once' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER channel_profiles_guard BEFORE UPDATE ON channel_profiles FOR EACH ROW EXECUTE FUNCTION channel_profiles_guard();
CREATE TRIGGER channel_profiles_no_delete BEFORE DELETE ON channel_profiles FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER channel_profiles_no_truncate BEFORE TRUNCATE ON channel_profiles FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER channel_profiles_brand_of_tenant BEFORE INSERT ON channel_profiles
  FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant();
"""


def _events(kinds: str) -> None:
    op.execute("ALTER TABLE piece_control_events DROP CONSTRAINT piece_control_events_event_check")
    op.execute(f"ALTER TABLE piece_control_events ADD CONSTRAINT piece_control_events_event_check CHECK (event IN ({kinds}))")


def _rules(sql: str) -> None:
    """``privacy_rules`` is written by migrations only; its owner is bound too, so the binding is lifted for this statement."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(PROFILES)
    op.execute("ALTER TABLE channel_profiles ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE channel_profiles FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY channel_profiles_brand ON channel_profiles USING ({OWN}) WITH CHECK ({OWN})")
    op.execute(f"GRANT SELECT, INSERT ON channel_profiles TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (state, decided_by, decided_at, decision_note) ON channel_profiles TO {APP_ROLE}")
    _events(EVENTS + ", 'evidence_added'")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES ('channel_profiles', 'ERASE', 'the profile of a channel and the"
           " people who look after it') ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    for t in ("channel_profiles", "piece_control_events"):  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM channel_profiles) OR EXISTS (SELECT 1 FROM piece_control_events WHERE event = 'evidence_added') THEN
    RAISE EXCEPTION 'CHANNEL_PROFILES_PRESENT: 0087 cannot be downgraded while a profile or added evidence is recorded';
  END IF;
END $$""")
    op.execute("ALTER TABLE piece_control_events FORCE ROW LEVEL SECURITY")
    _events(EVENTS)
    _rules("DELETE FROM privacy_rules WHERE table_name = 'channel_profiles'")
    op.execute("DROP TABLE channel_profiles")
    op.execute("DROP FUNCTION channel_profiles_guard()")
