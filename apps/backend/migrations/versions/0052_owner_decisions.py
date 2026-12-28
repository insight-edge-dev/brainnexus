"""Mission 44 (beyond RC4; sandbox, pre-T00): the owner decision register. Additive.

``owner_decisions``: one row for each decision a human platform administrator records about an item of the prepared list
(``core/owner_decisions.json``), with the person's name, a note and the hash of the wording that was on the screen.
Append-only: a changed mind is a new row that names the one before it. The rows belong to the platform operator's tenant
and are readable and writable only with the platform-admin claim, so no client ever sees them.

A row records what a person decided. Nothing reads it to activate a provider, spend, approve content or pass a gate.
Nothing is seeded.

Downgrade: refused while any decision exists (nothing is deleted); otherwise the table is dropped.

Revision ID: 0052_owner_decisions
Revises: 0051_parallel_steps
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0052_owner_decisions"
down_revision = "0051_parallel_steps"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
T = "owner_decisions"
MINE = ("(tenant_id = current_setting('app.tenant_id', true) AND"
        " current_setting('app.platform_admin', true) = 'on')")

DDL = f"""
CREATE TABLE {T} (
  decision_id uuid PRIMARY KEY,
  seq bigint GENERATED ALWAYS AS IDENTITY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  item_id text NOT NULL CHECK (item_id ~ '^[A-Z][A-Z0-9-]{{2,59}}$'),
  item_sha256 text NOT NULL CHECK (item_sha256 ~ '^[0-9a-f]{{64}}$'),
  outcome text NOT NULL CHECK (outcome IN ('recommendation', 'other', 'later')),
  note text NOT NULL CHECK (length(btrim(note)) BETWEEN 3 AND 1000),
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  decided_by text NOT NULL CHECK (length(decided_by) BETWEEN 1 AND 200),
  replaces uuid NULL REFERENCES {T}(decision_id),
  decided_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX {T}_first_once ON {T} (tenant_id, item_id) WHERE replaces IS NULL;
CREATE UNIQUE INDEX {T}_replaced_once ON {T} (replaces) WHERE replaces IS NOT NULL;
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute(f"ALTER TABLE {T} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {T} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {T}_read ON {T} FOR SELECT USING ({MINE})")
    op.execute(f"CREATE POLICY {T}_insert ON {T} FOR INSERT WITH CHECK ({MINE})")
    op.execute(f"CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW"
               " EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT"
               " EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"GRANT SELECT, INSERT ON {T} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute(f"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM {T}) THEN
        RAISE EXCEPTION 'OWNER_DECISIONS_PRESENT: 0052 cannot be downgraded while decisions exist (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute(f"DROP TABLE {T}")
