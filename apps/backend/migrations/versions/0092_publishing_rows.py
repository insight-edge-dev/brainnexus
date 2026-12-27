"""Mission 45 lane PUBLISHING (PROPOSED, sandbox, pre-T00): four more kinds of registry entries, and where the
viewers of a video came from. Additive.

* ``next_step``: the purpose of a piece, what its reader can do next, the words that say it and the registered page.
* ``discovery``: one person looked for a channel at one place on one day; never a rank.
* ``audience``: until when one person says that the audience of a channel is not tired of posts.
* ``origin``: which piece a result of unknown origin came from, when a person finds out later; it is never counted.

All are ordinary entries of ``registry_entries``: append-only, forced row security, a second person approves.

* ``youtube_video_viewing``: the platform's answers about one video: its traffic sources and how far it was watched. Append-only; the
  newest answer counts. A deletion of the client's data takes it along (``privacy_rules``).

Downgrade: refused while such an entry or answer is recorded.

Revision ID: 0092_publishing_rows
Revises: 0095_published_reviews
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0092_publishing_rows"
down_revision = "0095_published_reviews"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
T = "youtube_video_viewing"
OWN = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"
TABLE = f"""
CREATE TABLE {T} (
  viewing_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  video_id text NOT NULL CHECK (video_id ~ '^[A-Za-z0-9_-]{{11}}$'),
  kind text NOT NULL CHECK (kind IN ('traffic', 'retention')),
  period_start date NOT NULL,
  period_end date NOT NULL,
  rows jsonb NOT NULL CHECK (jsonb_typeof(rows) = 'array'),
  synthetic boolean NOT NULL,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (period_end >= period_start)
);
CREATE INDEX {T}_of ON {T} (tenant_id, account_id, video_id, kind, created_at DESC);
CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_brand_of_tenant BEFORE INSERT ON {T} FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant();
ALTER TABLE {T} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {T} FORCE ROW LEVEL SECURITY;
CREATE POLICY {T}_brand ON {T} USING ({OWN}) WITH CHECK ({OWN});
GRANT SELECT, INSERT ON {T} TO {APP_ROLE};
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again in the same transaction (as in 0081)."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")

OLD = "'consent','destination','link_rule','callback_source','journey','metric','visit_rule','made_public'"


def _registries(kinds: str) -> None:
    op.execute("ALTER TABLE registry_entries DROP CONSTRAINT registry_entries_registry_check")
    op.execute(f"ALTER TABLE registry_entries ADD CONSTRAINT registry_entries_registry_check CHECK (registry IN ({kinds}))")


def upgrade() -> None:
    _registries(OLD + ",'next_step','discovery','audience','origin'")
    op.execute(TABLE)
    op.execute("SELECT apply_access_scope()")
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'ERASE', 'where the viewers of a video came from and how far they watched')")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE registry_entries NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM registry_entries WHERE registry IN ('next_step', 'discovery', 'audience', 'origin'))
     OR EXISTS (SELECT 1 FROM youtube_video_viewing) THEN
    RAISE EXCEPTION 'PUBLISHING_ROWS_PRESENT: 0092 cannot be downgraded while one of its entries is recorded';
  END IF;
END $$""")
    op.execute("ALTER TABLE registry_entries FORCE ROW LEVEL SECURITY")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{T}'")
    op.execute(f"DROP TABLE {T}")
    _registries(OLD)
