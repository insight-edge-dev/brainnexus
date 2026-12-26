"""Mission 45 lane BRAIN (sandbox, pre-T00). Claims two people stand behind, and withdrawals that reach the pieces. Additive.

* ``brand_claims``: a statement a person enters, with at least two sources and their words, an optional calculation, where
  and how long it holds, and the memory chunk that carries it. Append-only.
* ``brand_claim_decisions``: what others decided about it. Append-only; a trigger keeps the roles apart (nobody reviews
  their own claim, the second confirmation and the answer to a doubt come from somebody else, nothing follows an end).
* ``revocation_tombstones.subject_kind`` also accepts ``knowledge_item``, ``knowledge_grant`` and ``claim_challenge``.
* ``client_intelligence_items`` and ``shared_knowledge_items``: who withdrew an entry, when and why.

Downgrade: tables and columns are dropped; the earlier list of kinds binds new rows only (append-only table).

Revision ID: 0072_claims_and_withdrawals
Revises: 0066_recorded_facts
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0072_claims_and_withdrawals"
down_revision = "0066_recorded_facts"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND = ("tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)")
KINDS = "'memory_chunk','memory_item','approval','presenter_consent'"
KIND_CHECK = "revocation_tombstones_subject_kind_check"
ITEMS = ("client_intelligence_items", "shared_knowledge_items")
TABLES = ("brand_claims", "brand_claim_decisions")

DDL = """
CREATE TABLE brand_claims (
  claim_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  statement text NOT NULL CHECK (length(btrim(statement)) BETWEEN 10 AND 500),
  statement_sha256 text NOT NULL CHECK (statement_sha256 ~ '^[0-9a-f]{64}$'),
  kind text NOT NULL CHECK (kind IN ('fact', 'number', 'regulated')),
  topic text NULL CHECK (topic IS NULL OR length(topic) BETWEEN 3 AND 200),
  jurisdiction text NULL CHECK (jurisdiction IS NULL OR length(jurisdiction) BETWEEN 2 AND 80),
  sources jsonb NOT NULL CHECK (jsonb_typeof(sources) = 'array' AND jsonb_array_length(sources) BETWEEN 2 AND 10),
  calculation jsonb NULL,
  expires_at timestamptz NULL,
  chunk_id uuid NOT NULL UNIQUE REFERENCES memory_chunks(chunk_id),
  submitted_by text NOT NULL CHECK (length(submitted_by) BETWEEN 1 AND 200),
  submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT brand_claims_regulated_bounded CHECK (kind <> 'regulated' OR (jurisdiction IS NOT NULL AND expires_at IS NOT NULL)),
  CONSTRAINT brand_claims_scope_key UNIQUE (claim_id, tenant_id, brand_id)
);
CREATE INDEX brand_claims_brand_idx ON brand_claims (tenant_id, brand_id, submitted_at DESC);

CREATE TABLE brand_claim_decisions (
  decision_id uuid PRIMARY KEY,
  claim_id uuid NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  decision text NOT NULL CHECK (decision IN ('supported', 'expert_confirmed', 'rejected', 'challenged', 'upheld', 'withdrawn')),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  note text NOT NULL CHECK (length(btrim(note)) BETWEEN 3 AND 500),
  checked jsonb NOT NULL DEFAULT '[]'::jsonb,
  decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (claim_id, tenant_id, brand_id) REFERENCES brand_claims (claim_id, tenant_id, brand_id)
);
CREATE INDEX brand_claim_decisions_claim_idx ON brand_claim_decisions (claim_id, decided_at);
CREATE UNIQUE INDEX brand_claim_decisions_once ON brand_claim_decisions (claim_id, decision)
  WHERE decision IN ('supported', 'expert_confirmed', 'rejected', 'withdrawn');

CREATE FUNCTION brand_claim_decisions_apart() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE author text; what text; supporter text; doubt record;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('claim:' || NEW.claim_id::text));
  SELECT submitted_by, kind INTO author, what FROM brand_claims WHERE claim_id = NEW.claim_id;
  SELECT actor_id INTO supporter FROM brand_claim_decisions WHERE claim_id = NEW.claim_id AND decision = 'supported';
  SELECT decision, actor_id INTO doubt FROM brand_claim_decisions
   WHERE claim_id = NEW.claim_id AND decision IN ('challenged', 'upheld') ORDER BY decided_at DESC LIMIT 1;
  IF EXISTS (SELECT 1 FROM brand_claim_decisions WHERE claim_id = NEW.claim_id AND decision IN ('rejected', 'withdrawn')) THEN
    RAISE EXCEPTION 'this claim is closed' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.decision IN ('supported', 'expert_confirmed', 'rejected', 'upheld') AND NEW.actor_id = author THEN
    RAISE EXCEPTION 'the author of a claim cannot decide about it' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.decision = 'expert_confirmed' AND (what <> 'regulated' OR supporter IS NULL OR supporter = NEW.actor_id) THEN
    RAISE EXCEPTION 'the second confirmation needs a reviewed regulated claim and another person' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.decision = 'rejected' AND supporter IS NOT NULL AND (what <> 'regulated' OR EXISTS (
       SELECT 1 FROM brand_claim_decisions WHERE claim_id = NEW.claim_id AND decision = 'expert_confirmed')) THEN
    RAISE EXCEPTION 'a claim in use is doubted or withdrawn, not rejected' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.decision = 'challenged' AND (supporter IS NULL OR doubt.decision = 'challenged') THEN
    RAISE EXCEPTION 'only a reviewed claim without an open doubt can be doubted' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.decision = 'upheld' AND (doubt.decision IS DISTINCT FROM 'challenged' OR doubt.actor_id = NEW.actor_id) THEN
    RAISE EXCEPTION 'an open doubt is answered by another person' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER brand_claim_decisions_apart BEFORE INSERT ON brand_claim_decisions
  FOR EACH ROW EXECUTE FUNCTION brand_claim_decisions_apart();
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({BRAND}) WITH CHECK ({BRAND})")
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute(f"ALTER TABLE revocation_tombstones DROP CONSTRAINT {KIND_CHECK}")
    op.execute(f"ALTER TABLE revocation_tombstones ADD CONSTRAINT {KIND_CHECK} CHECK (subject_kind IN"
               f" ({KINDS},'knowledge_item','knowledge_grant','claim_challenge'))")
    for t in ITEMS:
        op.execute(f"ALTER TABLE {t} ADD COLUMN revoked_by text CHECK (length(revoked_by) BETWEEN 1 AND 200),"
                   " ADD COLUMN revoked_at timestamptz, ADD COLUMN revoke_reason text CHECK (length(revoke_reason) <= 500)")


def downgrade() -> None:
    for t in ITEMS:
        op.execute(f"ALTER TABLE {t} DROP COLUMN revoke_reason, DROP COLUMN revoked_at, DROP COLUMN revoked_by")
    op.execute(f"ALTER TABLE revocation_tombstones DROP CONSTRAINT {KIND_CHECK}")
    op.execute(f"ALTER TABLE revocation_tombstones ADD CONSTRAINT {KIND_CHECK} CHECK (subject_kind IN ({KINDS})) NOT VALID")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
    op.execute("DROP FUNCTION IF EXISTS brand_claim_decisions_apart()")
