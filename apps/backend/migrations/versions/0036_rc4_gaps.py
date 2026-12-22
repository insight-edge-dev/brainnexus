"""Mission 39 lane J (2026-12-23): RC4 gap closure for invitations (sandbox, pre-T00; PROPOSED beyond RC4).

* ``client_invitations`` gains ``idempotency_key`` (8..200 chars) and ``request_sha256`` (64 hex): an invitation
  create that carries an ``Idempotency-Key`` is unique per (client, key). A replay with the same key and the same
  request returns the stored invitation **without** its token (the token is still returned exactly once); the same
  key with a different request is refused. Both columns are written only at INSERT (the existing guard trigger keeps
  every other term immutable; no UPDATE grant is added for them).
* ``client_invitation_attempts.outcome`` gains ``started``: every ``POST /invitations/accept/start`` for a known
  client is recorded (no subject, no token, no IP), so a client-wide attempt limit can be enforced on login starts and
  on refused acceptances, in addition to the existing per-identity limit.

Forced RLS on both tables is unchanged (no policy added or relaxed). Reversible: the downgrade drops the two columns
and their index and restores the 0033 outcome CHECK; it refuses (raises) while a ``started`` attempt row exists,
because attempt history is append-only and never deleted.

Revision ID: 0036_rc4_gaps
Revises: 0037_media_artifacts (chain 0035 -> 0037 -> 0036; numbering out of order, chain linear)
"""

from alembic import op

revision = "0036_rc4_gaps"
down_revision = "0037_media_artifacts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE client_invitations"
               " ADD COLUMN idempotency_key text NULL CHECK (idempotency_key IS NULL OR"
               " length(idempotency_key) BETWEEN 8 AND 200),"
               " ADD COLUMN request_sha256 text NULL CHECK (request_sha256 IS NULL OR request_sha256 ~ '^[0-9a-f]{64}$'),"
               " ADD CONSTRAINT client_invitations_idem_pair CHECK ((idempotency_key IS NULL) = (request_sha256 IS NULL))")
    op.execute("CREATE UNIQUE INDEX client_invitations_idempotency ON client_invitations (tenant_id, idempotency_key)"
               " WHERE idempotency_key IS NOT NULL")
    op.execute("ALTER TABLE client_invitation_attempts DROP CONSTRAINT client_invitation_attempts_outcome_check")
    op.execute("ALTER TABLE client_invitation_attempts ADD CONSTRAINT client_invitation_attempts_outcome_check"
               " CHECK (outcome IN ('accepted','refused','started'))")
    op.execute("CREATE INDEX client_invitation_attempts_client ON client_invitation_attempts"
               " (tenant_id, outcome, created_at)")
    # The 0033 guard lists the immutable terms explicitly; the two new columns are immutable too.
    op.execute("""
CREATE OR REPLACE FUNCTION client_invitations_idem_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
     OR NEW.request_sha256 IS DISTINCT FROM OLD.request_sha256 THEN
    RAISE EXCEPTION 'invitation idempotency terms are immutable' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END $$""")
    op.execute("CREATE TRIGGER client_invitations_idem_guard BEFORE UPDATE ON client_invitations"
               " FOR EACH ROW EXECUTE FUNCTION client_invitations_idem_guard()")


def downgrade() -> None:
    op.execute("""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM client_invitation_attempts WHERE outcome = 'started') THEN
    RAISE EXCEPTION 'started attempt rows exist: attempt history is append-only (refusing downgrade)';
  END IF;
END $$""")
    op.execute("DROP TRIGGER IF EXISTS client_invitations_idem_guard ON client_invitations")
    op.execute("DROP FUNCTION IF EXISTS client_invitations_idem_guard()")
    op.execute("DROP INDEX IF EXISTS client_invitation_attempts_client")
    op.execute("ALTER TABLE client_invitation_attempts DROP CONSTRAINT client_invitation_attempts_outcome_check")
    op.execute("ALTER TABLE client_invitation_attempts ADD CONSTRAINT client_invitation_attempts_outcome_check"
               " CHECK (outcome IN ('accepted','refused'))")
    op.execute("DROP INDEX IF EXISTS client_invitations_idempotency")
    op.execute("ALTER TABLE client_invitations DROP CONSTRAINT IF EXISTS client_invitations_idem_pair,"
               " DROP COLUMN IF EXISTS request_sha256, DROP COLUMN IF EXISTS idempotency_key")
