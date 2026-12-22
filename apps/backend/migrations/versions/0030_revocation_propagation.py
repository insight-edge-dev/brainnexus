"""Mission 38 lane I: revocation tombstones, independent reinstatements and derived-artefact holds (sandbox, pre-T00).

QA501-Q07-03 / QA501-Q02-04 / QA501-Q07-06 / T088 (design: docs/sandbox/M38_EGRESS_AND_REVOCATION.md). Additive.

* ``revocation_tombstones``: one row per revocation event (memory chunk revocation, brand-memory retraction, W26
  approval revocation, presenter consent revocation). It names the subject *and* its content hash, so a re-inserted
  row (restore from a backup that predates the revocation, replay, re-ingestion of the same content hash) is still
  matched. ``generation`` versions repeated revocations of the same subject. ``revoked_by_ref`` names the artefact
  that performed the revocation (e.g. the W26 execution): it records the revocation and is never "derived" from it.
  No content is stored (ids, hashes, a reason digest).
* ``revocation_reinstatements``: an independent named human lifting one tombstone (never the revoker; a DB CHECK
  requires ``reviewer_human``). At most one per tombstone. A tombstone is *active* while it has no reinstatement.
* ``derived_artifact_holds``: an artefact (Central Brain execution / production run / content package, context
  handoff, approval, media asset, memory embedding) that a deterministic sweep found to be derived from a tombstoned
  subject. A hold is active while its tombstone is active.

All three: brand-scoped FORCE RLS with the same predicate as ``memory_items``, SELECT + INSERT only for the app role,
``forbid_mutation`` triggers (UPDATE/DELETE/TRUNCATE refused). Tombstones are additionally journalled to an
HMAC-chained ledger outside the database backup set (``memory.revocation.TombstoneLedger``) and re-applied after a
restore (``reconcile_after_restore``): the database copy alone can be rolled back by a restore, the ledger cannot.

Revision ID: 0030_revocation_propagation
Revises: 0029_platform_directory (the head at 4e8762f; re-chain centrally if lanes add others)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0030_revocation_propagation"
down_revision = "0029_platform_directory"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND_PRED = ("tenant_id = current_setting('app.tenant_id', true)"
              " AND brand_id = current_setting('app.brand_id', true)")
HEX = r"~ '^[0-9a-f]{64}$'"

DDL = rf"""
CREATE TABLE revocation_tombstones (
  tombstone_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL CHECK (length(brand_id) BETWEEN 1 AND 200),
  subject_kind text NOT NULL CHECK (subject_kind IN ('memory_chunk','memory_item','approval','presenter_consent')),
  subject_id text NOT NULL CHECK (length(subject_id) BETWEEN 1 AND 200),
  content_sha256 text NULL CHECK (content_sha256 IS NULL OR content_sha256 {HEX}),
  generation integer NOT NULL CHECK (generation >= 1),
  source_event text NOT NULL CHECK (length(source_event) BETWEEN 1 AND 80),
  reason_sha256 text NOT NULL CHECK (reason_sha256 {HEX}),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  revoked_by_ref text NULL CHECK (revoked_by_ref IS NULL OR length(revoked_by_ref) BETWEEN 1 AND 200),
  restored_from_ledger boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, brand_id, subject_kind, subject_id, generation)
);
CREATE INDEX revocation_tombstones_hash_idx ON revocation_tombstones (tenant_id, brand_id, content_sha256);
CREATE INDEX revocation_tombstones_subject_idx ON revocation_tombstones (tenant_id, brand_id, subject_id);

CREATE TABLE revocation_reinstatements (
  reinstatement_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  tombstone_id uuid NOT NULL UNIQUE REFERENCES revocation_tombstones(tombstone_id),
  reviewer_id text NOT NULL CHECK (length(reviewer_id) BETWEEN 1 AND 200),
  reviewer_human boolean NOT NULL CHECK (reviewer_human),
  note_sha256 text NOT NULL CHECK (note_sha256 {HEX}),
  restored_from_ledger boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE derived_artifact_holds (
  hold_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  artifact_kind text NOT NULL CHECK (artifact_kind IN ('brain_execution','context_handoff','approval','media_asset',
                                                       'memory_embedding')),
  artifact_id text NOT NULL CHECK (length(artifact_id) BETWEEN 1 AND 200),
  tombstone_id uuid NOT NULL REFERENCES revocation_tombstones(tombstone_id),
  matched_ref text NOT NULL CHECK (length(matched_ref) BETWEEN 1 AND 200),
  via text NOT NULL CHECK (via IN ('direct','propagated')),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (artifact_kind, artifact_id, tombstone_id)
);
CREATE INDEX derived_artifact_holds_artifact_idx ON derived_artifact_holds (tenant_id, brand_id, artifact_kind,
                                                                           artifact_id);
"""

TABLES = ("revocation_tombstones", "revocation_reinstatements", "derived_artifact_holds")


def upgrade() -> None:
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
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
