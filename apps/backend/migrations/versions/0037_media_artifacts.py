"""Mission 39 lane F (2026-12-23): media production job types on the dedicated media workers (sandbox, pre-T00).

Extends the existing ``media_jobs`` table (no new table): its ``job_type`` CHECK gains

* ``production_render``  end-to-end production of one format (script -> storyboard -> motion scenes -> narration
                         alignment -> mix/loudness -> subtitles -> thumbnail -> validation -> rights manifest -> preview
                         package; ``media/composer``);
* ``voiced_video``       W08/W09 render over a stored provider voice (previously API in-process only);
* ``delivery_transcode`` delivery-profile transcode of a stored MP4 (previously API in-process only).

Artifact checksums, rights and lifecycle stay in the existing ``media_assets`` registry (0016: sha256, backend
``local``/``s3``, storage key, provenance, rights status, retention, state machine) and revocation holds in
``derived_artifact_holds`` (0030); so no artifact table is added. Forced RLS on ``media_jobs`` is unchanged (this
migration touches only the CHECK constraint).

Reversible: the downgrade restores the Mission 38 list and refuses (raises) while a row of a new type exists, because
``media_jobs`` history is never deleted.

Revision ID: 0037_media_artifacts
Revises: 0035_whatsapp_gateway (re-chained centrally: 0033 -> 0035 -> 0037)
"""

from alembic import op

revision = "0037_media_artifacts"
down_revision = "0035_whatsapp_gateway"  # re-chained centrally at integration
branch_labels = None
depends_on = None

OLD = ("'video_render','audio_voiceover','subtitles','image_static','carousel','presenter_timeline',"
       "'presenter_clip','media_validation','content_package'")
NEW = OLD + ",'production_render','voiced_video','delivery_transcode'"


def upgrade() -> None:
    op.execute("ALTER TABLE media_jobs DROP CONSTRAINT media_jobs_job_type_check")
    op.execute(f"ALTER TABLE media_jobs ADD CONSTRAINT media_jobs_job_type_check CHECK (job_type IN ({NEW}))")


def downgrade() -> None:
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM media_jobs WHERE job_type IN "
               "('production_render','voiced_video','delivery_transcode')) THEN RAISE EXCEPTION "
               "'0037 downgrade refused: media_jobs rows of the Mission 39 job types exist'; END IF; END $$")
    op.execute("ALTER TABLE media_jobs DROP CONSTRAINT media_jobs_job_type_check")
    op.execute(f"ALTER TABLE media_jobs ADD CONSTRAINT media_jobs_job_type_check CHECK (job_type IN ({OLD}))")
