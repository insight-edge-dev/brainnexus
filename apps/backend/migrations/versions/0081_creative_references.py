"""Creative references of a brand and what was decided about them (Mission 45, PROPOSED beyond RC4; sandbox, pre-T00).

``creative_references``: one example a person gave, the right to use it, what was measured in it, what a person recorded and
whether it was approved or refused; of the brand's logo at most one version per ground is approved at a time.
``creative_reference_events``: who did what, append only. A reference is archived,
never deleted; its file belongs to the media library, which keeps its own rules for removal. ``creative_ratings``: what a person
answered about a finished piece before seeing its score; one answer each, never changed. The downgrade drops all three.

Revision ID: 0081_creative_references
Revises: 0065_commercial
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0081_creative_references"
down_revision = "0065_commercial"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
REF, EV, RT = "creative_references", "creative_reference_events", "creative_ratings"
HERE = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = coalesce(current_setting('app.brand_id', true), '')"
TABLES = f"""
CREATE TABLE {REF} (
  reference_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  kind text NOT NULL CHECK (kind IN ('logo', 'palette', 'typography', 'guideline', 'social_post', 'carousel', 'infographic', 'thumbnail', 'video',
                                     'presenter', 'example')),
  variant text NOT NULL DEFAULT 'any' CHECK (variant IN ('any', 'on_dark', 'on_light')),
  title text NOT NULL CHECK (length(title) BETWEEN 2 AND 160),
  asset_sha256 text NULL CHECK (asset_sha256 ~ '^[0-9a-f]{{64}}$'),
  mime_type text NULL CHECK (length(mime_type) <= 80),
  rights text NOT NULL CHECK (rights IN ('own', 'licensed', 'permission', 'public_example')),
  rights_note text NOT NULL DEFAULT '' CHECK (length(rights_note) <= 500),
  expires_on date NULL,
  verdict text NOT NULL DEFAULT 'pending' CHECK (verdict IN ('pending', 'approved', 'rejected')),
  verdict_reason text NULL CHECK (length(verdict_reason) BETWEEN 3 AND 500),
  decided_by text NULL,
  decided_at timestamptz NULL,
  measured jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(measured) = 'object' AND pg_column_size(measured) < 16000),
  analyzer text NOT NULL,
  recorded jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(recorded) = 'object' AND pg_column_size(recorded) < 4000),
  primary_colour text NULL CHECK (primary_colour ~ '^#[0-9A-F]{{6}}$'),
  accent_colour text NULL CHECK (accent_colour ~ '^#[0-9A-F]{{6}}$'),
  archived_at timestamptz NULL,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((verdict = 'pending') = (decided_at IS NULL) AND (decided_at IS NULL) = (decided_by IS NULL)),
  CHECK (asset_sha256 IS NOT NULL OR kind = 'palette'),
  CHECK (variant = 'any' OR kind = 'logo'),
  CHECK (kind <> 'logo' OR rights <> 'public_example')
);
CREATE UNIQUE INDEX {REF}_logo ON {REF} (tenant_id, brand_id, variant) WHERE kind = 'logo' AND verdict = 'approved' AND archived_at IS NULL;
CREATE UNIQUE INDEX {REF}_one ON {REF} (tenant_id, brand_id, kind, asset_sha256) WHERE archived_at IS NULL AND asset_sha256 IS NOT NULL;
CREATE INDEX {REF}_brand ON {REF} (tenant_id, brand_id, created_at DESC);
CREATE TRIGGER {REF}_no_delete BEFORE DELETE ON {REF} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {REF}_no_truncate BEFORE TRUNCATE ON {REF} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {REF} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {REF} FORCE ROW LEVEL SECURITY;
CREATE POLICY {REF}_read ON {REF} FOR SELECT USING ({HERE});
CREATE POLICY {REF}_insert ON {REF} FOR INSERT WITH CHECK ({HERE} AND verdict = 'pending' AND archived_at IS NULL);
CREATE POLICY {REF}_change ON {REF} FOR UPDATE USING ({HERE} AND archived_at IS NULL) WITH CHECK ({HERE});
GRANT SELECT, INSERT ON {REF} TO {APP_ROLE};
GRANT UPDATE (verdict, verdict_reason, decided_by, decided_at, recorded, primary_colour, accent_colour, archived_at) ON {REF} TO {APP_ROLE};

CREATE TABLE {EV} (
  event_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  reference_id uuid NOT NULL REFERENCES {REF}(reference_id),
  event text NOT NULL CHECK (event IN ('added', 'described', 'approved', 'rejected', 'archived')),
  actor text NOT NULL CHECK (length(actor) BETWEEN 1 AND 200),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object' AND pg_column_size(detail) < 8000),
  at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX {EV}_of ON {EV} (tenant_id, brand_id, reference_id, at);
CREATE TRIGGER {EV}_append_only BEFORE UPDATE OR DELETE ON {EV} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {EV}_no_truncate BEFORE TRUNCATE ON {EV} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {EV} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {EV} FORCE ROW LEVEL SECURITY;
CREATE POLICY {EV}_read ON {EV} FOR SELECT USING ({HERE});
CREATE POLICY {EV}_insert ON {EV} FOR INSERT WITH CHECK ({HERE});
GRANT SELECT, INSERT ON {EV} TO {APP_ROLE};

CREATE TABLE {RT} (
  rating_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  report_id text NOT NULL,
  rater text NOT NULL CHECK (length(rater) BETWEEN 1 AND 200),
  answers jsonb NOT NULL CHECK (jsonb_typeof(answers) = 'object' AND pg_column_size(answers) < 1000),
  promise text NOT NULL CHECK (promise IN ('kept', 'partly', 'broken', 'none')),
  publish boolean NOT NULL,
  note text NOT NULL DEFAULT '' CHECK (length(note) <= 1000 AND (publish OR length(note) >= 3)),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, brand_id, report_id, rater),
  FOREIGN KEY (tenant_id, brand_id, report_id) REFERENCES creative_qc_reports (tenant_id, brand_id, report_id)
);
CREATE TRIGGER {RT}_append_only BEFORE UPDATE OR DELETE ON {RT} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {RT}_no_truncate BEFORE TRUNCATE ON {RT} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {RT} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {RT} FORCE ROW LEVEL SECURITY;
CREATE POLICY {RT}_read ON {RT} FOR SELECT USING ({HERE});
CREATE POLICY {RT}_insert ON {RT} FOR INSERT WITH CHECK ({HERE});
GRANT SELECT, INSERT ON {RT} TO {APP_ROLE};
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` (0065) has no policy for writing, and its owner is bound too: only a migration may write there, so
    the owner's binding is lifted for this one statement and set again in the same transaction."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(TABLES)
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES "  # a deletion of the client's data takes them along
           + ", ".join(f"('{t}', 'ERASE', 'creative references, the logo and ratings of pieces')" for t in (RT, EV, REF))
           + " ON CONFLICT (table_name) DO NOTHING")  # 0065 names two of them already, with the same rule


def downgrade() -> None:
    _rules(f"DELETE FROM privacy_rules WHERE table_name IN ('{RT}', '{EV}', '{REF}')")
    op.execute(f"DROP TABLE {RT}")
    op.execute(f"DROP TABLE {EV}")
    op.execute(f"DROP TABLE {REF}")
