"""Registered journeys and callback sources, and stored conversions (Mission 45; official operations journey-enroll,
callback-enroll, conversion and conversion-count).

* The registries (0014) get two more kinds: ``journey`` (a published piece, the page it leads to, the source that reports
  and the consent) and ``callback_source`` (a website or shop that may report events, and the NAME of its key). A second
  person approves every entry, as for the others.
* ``callback_accounts``: one account at a provider belongs to one brand in the whole installation.
* ``conversion_events``: every click, conversion and reversal once. The key of the provider's event counts once in the whole
  installation; in one visit of one journey there is one click, one conversion and one reversal. Append-only, forced RLS.
  No name, address, number or device of a person has a column here.
* ``youtube_analytics_snapshots.revision``: the figures of one channel or video for one period are one series; a later
  answer of the platform is a higher revision that replaces the one before and is never added to it. Before, an answer that
  went back to an older value was taken for a repetition and lost.
* ``publication_jobs_final_receipt``: a publication with its receipt is final. No reset, hold or late answer reopens it. A job that is
  not sent yet can be moved to another time (the application may now write ``not_before``).

Downgrade refuses while one of these entries or events, or a repeated answer of the platform, exists.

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

SERIES = "tenant_id, youtube_channel_id, level, coalesce(video_id, ''), source, period_start, period_end, synthetic"
SNAPSHOTS = f"""
ALTER TABLE youtube_analytics_snapshots ADD COLUMN revision integer;
ALTER TABLE youtube_analytics_snapshots DISABLE TRIGGER youtube_analytics_snapshots_append_only;
UPDATE youtube_analytics_snapshots s SET revision = n.r FROM (SELECT snapshot_id, row_number() OVER (PARTITION BY {SERIES}
  ORDER BY created_at, snapshot_id) AS r FROM youtube_analytics_snapshots) n WHERE n.snapshot_id = s.snapshot_id;
ALTER TABLE youtube_analytics_snapshots ENABLE TRIGGER youtube_analytics_snapshots_append_only;
ALTER TABLE youtube_analytics_snapshots ALTER COLUMN revision SET NOT NULL;
DROP INDEX youtube_analytics_snapshots_dedup;
CREATE UNIQUE INDEX youtube_analytics_snapshots_series ON youtube_analytics_snapshots ({SERIES}, revision);
CREATE FUNCTION youtube_analytics_snapshots_next() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.revision <> 1 + coalesce((SELECT max(s.revision) FROM youtube_analytics_snapshots s WHERE s.tenant_id = NEW.tenant_id
      AND s.youtube_channel_id = NEW.youtube_channel_id AND s.level = NEW.level AND s.video_id IS NOT DISTINCT FROM NEW.video_id
      AND s.source = NEW.source AND s.period_start = NEW.period_start AND s.period_end = NEW.period_end
      AND s.synthetic = NEW.synthetic), 0) THEN
    RAISE EXCEPTION 'REVISION_ORDER: only the next revision of a series is accepted';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER youtube_analytics_snapshots_next BEFORE INSERT ON youtube_analytics_snapshots
  FOR EACH ROW EXECUTE FUNCTION youtube_analytics_snapshots_next();
"""
FINAL = """
CREATE FUNCTION publication_jobs_final_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state = 'PUBLISHED' AND ROW(NEW.state, NEW.platform_ref, NEW.receipt, NEW.asset_sha256, NEW.content, NEW.account_id,
      NEW.approval_id, NEW.synthetic, NEW.tenant_id, NEW.brand_id) IS DISTINCT FROM ROW(OLD.state, OLD.platform_ref, OLD.receipt,
      OLD.asset_sha256, OLD.content, OLD.account_id, OLD.approval_id, OLD.synthetic, OLD.tenant_id, OLD.brand_id) THEN
    RAISE EXCEPTION 'FINAL_RECEIPT: a publication with its receipt is never reopened or rewritten';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER publication_jobs_final_receipt BEFORE UPDATE ON publication_jobs
  FOR EACH ROW EXECUTE FUNCTION publication_jobs_final_receipt();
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
    op.execute("ALTER TABLE youtube_analytics_snapshots NO FORCE ROW LEVEL SECURITY")  # the numbering sees every row
    op.execute(SNAPSHOTS)
    op.execute("ALTER TABLE youtube_analytics_snapshots FORCE ROW LEVEL SECURITY")
    op.execute(FINAL)
    op.execute(f"GRANT UPDATE (not_before) ON publication_jobs TO {APP_ROLE}")


def downgrade() -> None:
    for t in ("registry_entries", "youtube_analytics_snapshots", *TABLES):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute("""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM conversion_events) OR EXISTS (SELECT 1 FROM callback_accounts)
         OR EXISTS (SELECT 1 FROM registry_entries WHERE registry IN ('callback_source','journey')) THEN
        RAISE EXCEPTION 'CONVERSIONS_PRESENT: 0071 cannot be downgraded while a journey, a source or an event is recorded';
      END IF;
      IF EXISTS (SELECT 1 FROM youtube_analytics_snapshots GROUP BY tenant_id, connection_id, level, coalesce(video_id, ''), source,
                 period_start, period_end, content_sha256 HAVING count(*) > 1) THEN
        RAISE EXCEPTION 'REVISIONS_PRESENT: 0071 cannot be downgraded while the platform repeated an earlier figure';
      END IF;
    END $$;
    """)
    op.execute("ALTER TABLE registry_entries FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE youtube_analytics_snapshots FORCE ROW LEVEL SECURITY")
    op.execute(f"REVOKE UPDATE (not_before) ON publication_jobs FROM {APP_ROLE}")
    op.execute("DROP TRIGGER publication_jobs_final_receipt ON publication_jobs")
    op.execute("DROP FUNCTION publication_jobs_final_receipt()")
    op.execute("DROP TRIGGER youtube_analytics_snapshots_next ON youtube_analytics_snapshots")
    op.execute("DROP FUNCTION youtube_analytics_snapshots_next()")
    op.execute("DROP INDEX youtube_analytics_snapshots_series")
    op.execute("ALTER TABLE youtube_analytics_snapshots DROP COLUMN revision")
    op.execute("CREATE UNIQUE INDEX youtube_analytics_snapshots_dedup ON youtube_analytics_snapshots (tenant_id, connection_id, level,"
               " coalesce(video_id, ''), source, period_start, period_end, content_sha256)")
    op.execute("DROP TABLE conversion_events")
    op.execute("DROP TABLE callback_accounts")
    _registries(OLD)
