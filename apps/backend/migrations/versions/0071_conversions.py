"""Registered journeys and callback sources, and stored conversions (Mission 45; official operations journey-enroll,
callback-enroll, conversion and conversion-count).

* The registries (0014) get two more kinds: ``journey`` (a published piece, the page it leads to, the source that reports
  and the consent) and ``callback_source`` (a website or shop that may report events, and the NAME of its key). A second
  person approves every entry, as for the others.
* ``callback_accounts``: one account at a provider belongs to one brand in the whole installation.
* ``conversion_events``: every click, conversion and reversal once. The key of the provider's event counts once in the whole
  installation; in one visit of one journey there is one click, one conversion and one reversal. Append-only, forced RLS.
  No name, address, number or device of a person has a column here.

Downgrade refuses while one of these entries or events exists.

Revision ID: 0071_conversions
Revises: 0064_youtube_release
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0071_conversions"
down_revision = "0064_youtube_release"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND_PRED = ("tenant_id = current_setting('app.tenant_id', true)"
              " AND brand_id = current_setting('app.brand_id', true)")
OLD = "'consent','destination','link_rule'"
TABLES = ("callback_accounts", "conversion_events")

DDL = """
CREATE TABLE callback_accounts (
  provider text NOT NULL CHECK (provider ~ '^[a-z0-9][a-z0-9-]{1,59}$'),
  provider_account text NOT NULL CHECK (length(provider_account) BETWEEN 1 AND 120),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (provider, provider_account)
);
CREATE TABLE conversion_events (
  event_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  journey text NOT NULL,
  journey_entry_id uuid NOT NULL REFERENCES registry_entries(entry_id),
  job_id uuid NOT NULL REFERENCES publication_jobs(job_id),
  destination text NOT NULL,
  consent_ref text NOT NULL,
  recorded_via text NOT NULL CHECK (recorded_via IN ('callback','person')),
  provider text NOT NULL,
  provider_account text NOT NULL,
  provider_event text NOT NULL CHECK (length(provider_event) BETWEEN 1 AND 200),
  visit text NOT NULL CHECK (visit ~ '^[A-Za-z0-9_-]{8,64}$'),
  kind text NOT NULL CHECK (kind IN ('click','conversion','reversal')),
  reverses uuid NULL UNIQUE REFERENCES conversion_events(event_id),
  occurred_at timestamptz NOT NULL,
  synthetic boolean NOT NULL,
  recorded_by text NOT NULL,
  evidence_ref text NULL CHECK (evidence_ref IS NULL OR length(evidence_ref) BETWEEN 3 AND 300),
  body_sha256 text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{64}$'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((kind = 'reversal') = (reverses IS NOT NULL)),
  CHECK ((recorded_via = 'person') = (evidence_ref IS NOT NULL)),
  UNIQUE (provider, provider_account, provider_event),
  UNIQUE (tenant_id, brand_id, journey, visit, kind)
);
CREATE INDEX conversion_events_time_idx ON conversion_events (tenant_id, brand_id, occurred_at);
"""


def _registries(kinds: str) -> None:
    op.execute("ALTER TABLE registry_entries DROP CONSTRAINT registry_entries_registry_check")
    op.execute(f"ALTER TABLE registry_entries ADD CONSTRAINT registry_entries_registry_check CHECK (registry IN ({kinds}))")


def upgrade() -> None:
    _registries(OLD + ",'callback_source','journey'")
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t}"
                   " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}"
                   " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")


def downgrade() -> None:
    for t in ("registry_entries", *TABLES):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute("""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM conversion_events) OR EXISTS (SELECT 1 FROM callback_accounts)
         OR EXISTS (SELECT 1 FROM registry_entries WHERE registry IN ('callback_source','journey')) THEN
        RAISE EXCEPTION 'CONVERSIONS_PRESENT: 0071 cannot be downgraded while a journey, a source or an event is recorded';
      END IF;
    END $$;
    """)
    op.execute("ALTER TABLE registry_entries FORCE ROW LEVEL SECURITY")
    op.execute("DROP TABLE conversion_events")
    op.execute("DROP TABLE callback_accounts")
    _registries(OLD)
