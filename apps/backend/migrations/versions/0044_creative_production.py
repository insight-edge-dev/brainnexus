"""Mission 41 lane C: creative production records (operator OP-07, OP-16; 2026-12-24; sandbox, pre-T00). Additive.

Operator-approved beyond RC4. PostgreSQL keeps the plans, the Creative DNA library and the QC verdicts; rendered bytes
stay in the media store (local, S3 or Cloudinary) and are referenced by sha256.
* ``media_jobs.job_type`` also accepts ``creative_render`` (every earlier type kept).
* ``creative_briefs``: one structured brief (``bn.creative_brief.v2``) per row, key (tenant, brand, brief_id); the
  status is always BRIEF_READY_PENDING_HUMAN_REVIEW and ``approval_effect`` NONE (a brief approves nothing).
* ``creative_dna_profiles``: deterministic insights from one eligible research reference. Composite foreign key
  (source_id, tenant_id, brand_id) to ``research_sources`` (a profile can only cite a source of the SAME tenant and
  brand) and a recorded ``permission_basis``; the research item is referenced by id only (retention deletes items).
* ``creative_qc_reports``: one QC verdict per row (QC_PASSED_PENDING_HUMAN_REVIEW | REPAIR_REQUIRED | HELD), composite
  foreign key to its brief; ``human_acceptance`` is CHECKed to NOT_ACCEPTED: commercial acceptance is a separate,
  independent human step that this lane never records.
All three: ENABLE + FORCE RLS with the 0016 brand predicate, SELECT and INSERT only for the application role, and
``forbid_mutation`` triggers refuse UPDATE / DELETE / TRUNCATE (append-only history).
Downgrade: refused while any creative row or ``creative_render`` job exists (nothing is deleted). FORCE RLS binds the
owner this migration runs as and no tenant is set, so FORCE is lifted on the four tables only for that guard query,
inside the single migration transaction, and restored before the tables are dropped. Proven by
``tests/test_m41_lc_0044_migration.py``.
Mission 41 central merge: drafted as 0043 on top of 0041; renumbered to 0044 after 0043_category_intelligence
(Lane D), with no change to its DDL (no object of 0042/0043 is created or altered here).

Revision ID: 0044_creative_production
Revises: 0043_category_intelligence
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0044_creative_production"
down_revision = "0043_category_intelligence"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND_PRED = ("tenant_id = current_setting('app.tenant_id', true)"
              " AND brand_id = current_setting('app.brand_id', true)")
TABLES = ("creative_briefs", "creative_dna_profiles", "creative_qc_reports")
OLD_TYPES = ("'video_render','audio_voiceover','subtitles','image_static','carousel','presenter_timeline',"
             "'presenter_clip','media_validation','content_package','production_render','voiced_video',"
             "'delivery_transcode'")
NEW_TYPES = OLD_TYPES + ",'creative_render'"

DDL = r"""
CREATE TABLE creative_briefs (
  brief_id text NOT NULL CHECK (brief_id ~ '^bf-[0-9a-f]{16}$'),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  batch_id text NOT NULL CHECK (batch_id ~ '^bt-[0-9a-f]{16}$'),
  slot integer NOT NULL CHECK (slot BETWEEN 0 AND 11),
  format_key text NOT NULL CHECK (format_key ~ '^[a-z_]{3,40}$'),
  platform text NOT NULL CHECK (platform IN ('youtube','whatsapp')),
  topic_key text NOT NULL CHECK (length(topic_key) BETWEEN 1 AND 40),
  layout_family text NOT NULL CHECK (length(layout_family) BETWEEN 1 AND 40),
  brief jsonb NOT NULL CHECK (jsonb_typeof(brief) = 'object'),
  brief_sha256 text NOT NULL CHECK (brief_sha256 ~ '^[0-9a-f]{64}$'),
  status text NOT NULL CHECK (status = 'BRIEF_READY_PENDING_HUMAN_REVIEW'),
  approval_effect text NOT NULL CHECK (approval_effect = 'NONE'),
  synthetic boolean NOT NULL,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, brand_id, brief_id)
);
CREATE INDEX creative_briefs_batch_idx ON creative_briefs (tenant_id, brand_id, batch_id, slot);
CREATE INDEX creative_briefs_scope_idx ON creative_briefs (tenant_id, brand_id, created_at);

CREATE TABLE creative_dna_profiles (
  profile_id text NOT NULL CHECK (profile_id ~ '^dna-[0-9a-f]{16}$'),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  source_id uuid NOT NULL,
  reference_id text NOT NULL CHECK (reference_id ~ '^research:[0-9a-f-]{36}$'),
  permission_basis text NOT NULL CHECK (length(permission_basis) BETWEEN 1 AND 60),
  analyzer text NOT NULL CHECK (length(analyzer) BETWEEN 1 AND 80),
  insights jsonb NOT NULL CHECK (jsonb_typeof(insights) = 'object'),
  provenance jsonb NOT NULL CHECK (jsonb_typeof(provenance) = 'object'),
  analysis_sha256 text NOT NULL CHECK (analysis_sha256 ~ '^[0-9a-f]{64}$'),
  synthetic boolean NOT NULL,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, brand_id, profile_id),
  UNIQUE (tenant_id, brand_id, reference_id, analysis_sha256),
  FOREIGN KEY (source_id, tenant_id, brand_id) REFERENCES research_sources (source_id, tenant_id, brand_id)
);
CREATE INDEX creative_dna_profiles_scope_idx ON creative_dna_profiles (tenant_id, brand_id, created_at);

CREATE TABLE creative_qc_reports (
  report_id text NOT NULL CHECK (report_id ~ '^qc-[0-9a-f]{16}$'),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  brief_id text NOT NULL,
  job_id uuid NULL,
  verdict text NOT NULL CHECK (verdict IN ('QC_PASSED_PENDING_HUMAN_REVIEW','REPAIR_REQUIRED','HELD')),
  score numeric(5,2) NULL CHECK (score IS NULL OR score BETWEEN 0 AND 100),
  attempts integer NOT NULL CHECK (attempts BETWEEN 0 AND 10),
  report jsonb NOT NULL CHECK (jsonb_typeof(report) = 'object'),
  report_sha256 text NOT NULL CHECK (report_sha256 ~ '^[0-9a-f]{64}$'),
  human_acceptance text NOT NULL DEFAULT 'NOT_ACCEPTED' CHECK (human_acceptance = 'NOT_ACCEPTED'),
  synthetic boolean NOT NULL,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, brand_id, report_id),
  FOREIGN KEY (tenant_id, brand_id, brief_id) REFERENCES creative_briefs (tenant_id, brand_id, brief_id)
);
CREATE INDEX creative_qc_reports_brief_idx ON creative_qc_reports (tenant_id, brand_id, brief_id, created_at);
"""


def upgrade() -> None:
    op.execute("ALTER TABLE media_jobs DROP CONSTRAINT media_jobs_job_type_check")
    op.execute(f"ALTER TABLE media_jobs ADD CONSTRAINT media_jobs_job_type_check CHECK (job_type IN ({NEW_TYPES}))")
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
    # Forced RLS binds the owner: lift FORCE for the guard query only, in this one transaction, then restore it.
    guarded = ("media_jobs", *TABLES)
    for t in guarded:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(r"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM media_jobs WHERE job_type = 'creative_render')
         OR EXISTS (SELECT 1 FROM creative_briefs)
         OR EXISTS (SELECT 1 FROM creative_dna_profiles)
         OR EXISTS (SELECT 1 FROM creative_qc_reports) THEN
        RAISE EXCEPTION 'CREATIVE_ROWS_PRESENT: 0044 cannot be downgraded while creative briefs, Creative DNA'
                        ' profiles, QC reports or creative_render jobs exist (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute("ALTER TABLE media_jobs FORCE ROW LEVEL SECURITY")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
    op.execute("ALTER TABLE media_jobs DROP CONSTRAINT media_jobs_job_type_check")
    op.execute(f"ALTER TABLE media_jobs ADD CONSTRAINT media_jobs_job_type_check CHECK (job_type IN ({OLD_TYPES}))")
