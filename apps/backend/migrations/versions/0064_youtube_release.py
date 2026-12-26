"""Release by hand for YouTube, and a real channel authorization (Mission 45; PROPOSED, beyond RC4).

``manual_releases`` (0059) knew WhatsApp only. It now names its platform; the link of the channel and the link of the post
must have the form of that platform. A link counts once in the whole installation. A real YouTube job is PUBLISHED only
through its placed release, as a WhatsApp job already is. Nothing opens: the gate stays closed by default.

``social_accounts.authorization_state`` gets ``authorized``: a real grant could only be recorded as "pending" before.

Downgrade refuses while a YouTube release or a real authorization exists: neither has a place in the older tables.

Revision ID: 0064_youtube_release
Revises: 0061_owner_test_budget
"""

from alembic import op

revision = "0064_youtube_release"
down_revision = "0061_owner_test_budget"
branch_labels = None
depends_on = None

WA = "^https://(www[.])?whatsapp[.]com/channel/[A-Za-z0-9]{10,64}"
YT_CHANNEL = "^https://www[.]youtube[.]com/channel/UC[A-Za-z0-9_-]{22}$"
YT_VIDEO = "^https://www[.]youtube[.]com/watch[?]v=[A-Za-z0-9_-]{11}$"
STATES = "'none','pending','authorized_synthetic',{}'revoked'"

GUARD = """
CREATE OR REPLACE FUNCTION publication_jobs_real_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.synthetic IS DISTINCT FROM OLD.synthetic
      OR (NEW.platform IN ({platforms}) AND NOT NEW.synthetic AND NEW.state = 'PUBLISHED' AND OLD.state <> 'PUBLISHED'))
     AND (NEW.synthetic OR NOT EXISTS (SELECT 1 FROM manual_releases r WHERE r.tenant_id = NEW.tenant_id
          AND r.job_id = NEW.job_id AND r.state = 'PLACED')) THEN
    RAISE EXCEPTION 'a real publication needs its placed release' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""


def _states(extra: str) -> None:
    op.execute("ALTER TABLE social_accounts DROP CONSTRAINT social_accounts_authorization_state_check")
    op.execute("ALTER TABLE social_accounts ADD CONSTRAINT social_accounts_authorization_state_check CHECK"
               f" (authorization_state IN ({STATES.format(extra)}))")


def upgrade() -> None:
    op.execute(f"""
    ALTER TABLE manual_releases
      ADD COLUMN platform text NOT NULL DEFAULT 'whatsapp' CHECK (platform IN ('whatsapp', 'youtube')),
      DROP CONSTRAINT manual_releases_channel_url_check,
      DROP CONSTRAINT manual_releases_placement_url_check,
      ADD CONSTRAINT manual_releases_channel_url_check CHECK (channel_url ~ CASE platform
        WHEN 'whatsapp' THEN '{WA}$' ELSE '{YT_CHANNEL}' END),
      ADD CONSTRAINT manual_releases_placement_url_check CHECK (placement_url ~ CASE platform
        WHEN 'whatsapp' THEN '{WA}/[0-9]{{1,12}}$' ELSE '{YT_VIDEO}' END);
    CREATE UNIQUE INDEX manual_releases_link_once ON manual_releases
      ((regexp_replace(placement_url, '^https://(www[.])?', ''))) WHERE placement_url IS NOT NULL;
    CREATE FUNCTION manual_releases_platform_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NEW.platform IS DISTINCT FROM (SELECT j.platform FROM publication_jobs j WHERE j.job_id = NEW.job_id) THEN
        RAISE EXCEPTION 'a release is for the platform of its job' USING ERRCODE = 'check_violation';
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER manual_releases_platform_guard BEFORE INSERT OR UPDATE OF platform ON manual_releases
      FOR EACH ROW EXECUTE FUNCTION manual_releases_platform_guard();
    """)
    op.execute(GUARD.format(platforms="'whatsapp', 'youtube'"))
    _states("'authorized',")


def downgrade() -> None:
    for t in ("manual_releases", "social_accounts"):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute("""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM manual_releases WHERE platform = 'youtube') THEN
        RAISE EXCEPTION 'YOUTUBE_RELEASES_PRESENT: 0064 cannot be downgraded while a YouTube release is recorded';
      END IF;
      IF EXISTS (SELECT 1 FROM social_accounts WHERE authorization_state = 'authorized') THEN
        RAISE EXCEPTION 'REAL_AUTHORIZATION_PRESENT: 0064 cannot be downgraded while a channel is really authorized';
      END IF;
    END $$;
    """)
    _states("")
    op.execute(GUARD.format(platforms="'whatsapp'"))
    op.execute(f"""
    DROP TRIGGER manual_releases_platform_guard ON manual_releases;
    DROP FUNCTION manual_releases_platform_guard();
    DROP INDEX manual_releases_link_once;
    ALTER TABLE manual_releases
      DROP CONSTRAINT manual_releases_channel_url_check,
      DROP CONSTRAINT manual_releases_placement_url_check,
      ADD CONSTRAINT manual_releases_channel_url_check CHECK (channel_url ~ '{WA}$'),
      ADD CONSTRAINT manual_releases_placement_url_check CHECK (placement_url ~ '{WA}/[0-9]{{1,12}}$'),
      DROP COLUMN platform;
    """)
    for t in ("manual_releases", "social_accounts"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
