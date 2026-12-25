"""Manual release of one WhatsApp update (Mission 44; PROPOSED, beyond RC4). The gate is closed unless a deployed
installation switches it on; see ``publishing/manual_release.py`` and ADR-0075.

Additive. New: ``manual_releases`` (one row per attempt to publish one exact file and text to one channel by hand; one
open row in the whole installation) and ``manual_release_decisions`` (append-only: who did what and on which evidence).
The database itself keeps the order of the steps, the expiry and the separation of the people. ``publication_jobs``: a job
can stop being synthetic only while its release is PLACED, and a real WhatsApp job is PUBLISHED only through one.

Downgrade refuses while a release exists: that record would be lost.

Revision ID: 0059_manual_release
Revises: 0058_media_status
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0059_manual_release"
down_revision = "0058_media_status"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE, OWNER_ROLE = _DB.app_role, _DB.owner_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
SHA = "^[0-9a-f]{64}$"
CHANNEL = "^https://(www[.])?whatsapp[.]com/channel/[A-Za-z0-9]{10,64}"
OPEN = "('REQUESTED', 'REVIEWED', 'GO', 'PLACED')"
TABLES = ("manual_releases", "manual_release_decisions")

DDL = f"""
CREATE TABLE manual_releases (
  release_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  job_id uuid NOT NULL REFERENCES publication_jobs(job_id),
  approval_id uuid NOT NULL,
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ '{SHA}'),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '{SHA}'),
  channel_url text NOT NULL CHECK (channel_url ~ '{CHANNEL}$'),
  environment text NOT NULL CHECK (environment IN ('staging', 'production')),
  state text NOT NULL CHECK (state IN ('REQUESTED', 'REVIEWED', 'GO', 'PLACED', 'CLOSED', 'REVOKED', 'EXPIRED')),
  outcome text NULL CHECK (outcome IN ('PUBLISHED', 'NOT_PLACED')),
  author_keys text[] NOT NULL CHECK (cardinality(author_keys) >= 1),
  signer_keys text[] NOT NULL CHECK (cardinality(signer_keys) >= 1),
  requested_by text NOT NULL, requester_key text NOT NULL CHECK (requester_key ~ '^user:'),
  reviewed_by text NULL, reviewer_key text NULL CHECK (reviewer_key ~ '^user:'),
  go_by text NULL, go_key text NULL CHECK (go_key ~ '^user:'),
  placed_by text NULL, placer_key text NULL CHECK (placer_key ~ '^user:'),
  placement_url text NULL CHECK (placement_url ~ '{CHANNEL}/[0-9]{{1,12}}$'),
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (expires_at <= created_at + interval '7 days'),
  CHECK (state NOT IN ('REVIEWED', 'GO', 'PLACED', 'CLOSED') OR reviewer_key IS NOT NULL),
  CHECK (state NOT IN ('GO', 'PLACED', 'CLOSED') OR go_key IS NOT NULL),
  CHECK (state NOT IN ('PLACED', 'CLOSED') OR placer_key IS NOT NULL),
  CHECK ((state = 'CLOSED') = (outcome IS NOT NULL)),
  CHECK (coalesce(outcome, '') <> 'PUBLISHED' OR placement_url IS NOT NULL),
  CONSTRAINT manual_releases_reviewer_independent CHECK (reviewer_key IS NULL OR
    (reviewer_key <> requester_key AND NOT reviewer_key = ANY(author_keys) AND NOT reviewer_key = ANY(signer_keys))),
  CONSTRAINT manual_releases_go_separate CHECK (go_key IS NULL OR
    (go_key <> requester_key AND go_key <> reviewer_key AND NOT go_key = ANY(author_keys))),
  CONSTRAINT manual_releases_placer_separate CHECK (placer_key IS NULL OR
    (placer_key <> reviewer_key AND placer_key <> go_key AND NOT placer_key = ANY(author_keys)))
);
-- one canary: in the whole installation at most one release is open
CREATE UNIQUE INDEX manual_releases_one_open ON manual_releases ((true)) WHERE state IN {OPEN};
-- the same file goes to the same account once
CREATE UNIQUE INDEX manual_releases_once ON manual_releases (tenant_id, account_id, asset_sha256)
  WHERE state = 'PLACED' OR outcome = 'PUBLISHED';
CREATE INDEX manual_releases_job ON manual_releases (tenant_id, job_id);

CREATE TABLE manual_release_decisions (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  release_id uuid NOT NULL REFERENCES manual_releases(release_id),
  kind text NOT NULL CHECK (kind IN ('REQUEST', 'REVIEW', 'GO', 'PLACE', 'RECEIPT', 'NOT_PLACED', 'REVOKE')),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  human_key text NOT NULL CHECK (human_key ~ '^user:'),
  session_id text NOT NULL CHECK (length(session_id) BETWEEN 1 AND 64),
  reason text NOT NULL CHECK (length(reason) BETWEEN 3 AND 500),
  evidence_ref text NULL CHECK (length(evidence_ref) BETWEEN 3 AND 300),
  evidence_sha256 text NULL CHECK (evidence_sha256 ~ '{SHA}'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (kind NOT IN ('REVIEW', 'GO') OR (evidence_ref IS NOT NULL AND evidence_sha256 IS NOT NULL))
);
CREATE INDEX manual_release_decisions_release ON manual_release_decisions (tenant_id, release_id, seq);

CREATE FUNCTION manual_releases_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.state <> 'REQUESTED' OR NEW.reviewer_key IS NOT NULL OR NEW.go_key IS NOT NULL OR NEW.placer_key IS NOT NULL THEN
      RAISE EXCEPTION 'a release starts as a request' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF (NEW.release_id, NEW.tenant_id, NEW.brand_id, NEW.account_id, NEW.job_id, NEW.approval_id, NEW.asset_sha256,
      NEW.content_sha256, NEW.channel_url, NEW.environment, NEW.author_keys, NEW.signer_keys, NEW.requested_by,
      NEW.requester_key, NEW.created_at)
     IS DISTINCT FROM (OLD.release_id, OLD.tenant_id, OLD.brand_id, OLD.account_id, OLD.job_id, OLD.approval_id,
      OLD.asset_sha256, OLD.content_sha256, OLD.channel_url, OLD.environment, OLD.author_keys, OLD.signer_keys,
      OLD.requested_by, OLD.requester_key, OLD.created_at)
     OR (OLD.reviewer_key IS NOT NULL AND (NEW.reviewer_key, NEW.reviewed_by) IS DISTINCT FROM (OLD.reviewer_key, OLD.reviewed_by))
     OR (OLD.go_key IS NOT NULL AND (NEW.go_key, NEW.go_by) IS DISTINCT FROM (OLD.go_key, OLD.go_by))
     OR (OLD.placer_key IS NOT NULL AND (NEW.placer_key, NEW.placed_by) IS DISTINCT FROM (OLD.placer_key, OLD.placed_by)) THEN
    RAISE EXCEPTION 'what a release names does not change' USING ERRCODE = 'check_violation';
  END IF;
  IF NOT ((OLD.state, NEW.state) IN (('REQUESTED', 'REVIEWED'), ('REVIEWED', 'GO'), ('GO', 'PLACED'), ('PLACED', 'CLOSED'))
     OR (NEW.state IN ('REVOKED', 'EXPIRED') AND OLD.state IN ('REQUESTED', 'REVIEWED', 'GO'))) THEN
    RAISE EXCEPTION 'release state % -> % is not allowed', OLD.state, NEW.state USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.state IN ('REVIEWED', 'GO', 'PLACED') AND OLD.expires_at <= clock_timestamp() THEN
    RAISE EXCEPTION 'the release expired' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.state = 'EXPIRED' AND OLD.expires_at > clock_timestamp() THEN
    RAISE EXCEPTION 'the release is not expired' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.expires_at > OLD.expires_at THEN
    RAISE EXCEPTION 'a release is never extended' USING ERRCODE = 'check_violation';
  END IF;
  NEW.updated_at := clock_timestamp();
  RETURN NEW;
END $$;
CREATE TRIGGER manual_releases_guard BEFORE INSERT OR UPDATE ON manual_releases
  FOR EACH ROW EXECUTE FUNCTION manual_releases_guard();
CREATE TRIGGER manual_releases_no_delete BEFORE DELETE ON manual_releases FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER manual_release_decisions_append_only BEFORE UPDATE OR DELETE ON manual_release_decisions
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION publication_jobs_real_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.synthetic IS DISTINCT FROM OLD.synthetic
      OR (NEW.platform = 'whatsapp' AND NOT NEW.synthetic AND NEW.state = 'PUBLISHED' AND OLD.state <> 'PUBLISHED'))
     AND (NEW.synthetic OR NOT EXISTS (SELECT 1 FROM manual_releases r WHERE r.tenant_id = NEW.tenant_id
          AND r.job_id = NEW.job_id AND r.state = 'PLACED')) THEN
    RAISE EXCEPTION 'a real publication needs its placed release' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER publication_jobs_real_guard BEFORE UPDATE ON publication_jobs
  FOR EACH ROW EXECUTE FUNCTION publication_jobs_real_guard();

-- An expired release of any client must not keep the one open place. Says nothing about whose it was. The owner may only
-- look for the clients (policy manual_releases_sweep); each row is then changed in the scope of its own client.
CREATE FUNCTION manual_releases_expire() RETURNS void
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
  mine text := coalesce(current_setting('app.tenant_id', true), '');
  clients text[];
  t text;
BEGIN
  PERFORM set_config('app.manual_release_sweep', 'on', true);
  SELECT coalesce(array_agg(DISTINCT tenant_id), '{{}}') INTO clients FROM public.manual_releases
   WHERE state IN ('REQUESTED', 'REVIEWED', 'GO') AND expires_at <= clock_timestamp();
  PERFORM set_config('app.manual_release_sweep', '', true);
  FOREACH t IN ARRAY clients LOOP
    PERFORM set_config('app.tenant_id', t, true);
    UPDATE public.manual_releases SET state = 'EXPIRED'
     WHERE tenant_id = t AND state IN ('REQUESTED', 'REVIEWED', 'GO') AND expires_at <= clock_timestamp();
  END LOOP;
  PERFORM set_config('app.tenant_id', mine, true);
END $$;
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute("GRANT UPDATE (state, outcome, reviewed_by, reviewer_key, go_by, go_key, placed_by, placer_key, placement_url,"
               f" expires_at) ON manual_releases TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (synthetic) ON publication_jobs TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE manual_release_decisions_seq_seq TO {APP_ROLE}")
    op.execute(f'CREATE POLICY manual_releases_sweep ON manual_releases FOR SELECT TO "{OWNER_ROLE}"'
               " USING (current_setting('app.manual_release_sweep', true) = 'on')")
    op.execute("REVOKE ALL ON FUNCTION manual_releases_expire() FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION manual_releases_expire() TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("ALTER TABLE manual_releases NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute("""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM manual_releases) THEN
        RAISE EXCEPTION 'MANUAL_RELEASES_PRESENT: 0059 cannot be downgraded while a release is recorded (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute("DROP FUNCTION manual_releases_expire()")
    op.execute("DROP TRIGGER publication_jobs_real_guard ON publication_jobs")
    op.execute("DROP FUNCTION publication_jobs_real_guard()")
    op.execute(f"REVOKE UPDATE (synthetic) ON publication_jobs FROM {APP_ROLE}")
    op.execute("DROP TABLE manual_release_decisions")
    op.execute("DROP TABLE manual_releases")
    op.execute("DROP FUNCTION manual_releases_guard()")
