"""Mission 45 (sandbox, pre-T00): who said whether AI may read a source (TR15-01). Additive.

``ai_use`` is ``unknown`` until a person says ``allowed`` or ``refused``; ``ai_use_by`` / ``ai_use_at`` / ``ai_use_note`` keep who said it, when
and what they relied on. It stands on every register a text can come from: the brand's research sources, the knowledge sources of the client and
the platform, the entries of the library, and on the texts that were written down without a source (``research_items`` and the two item tables).

Everything recorded before this migration stays ``unknown``: it is held back from AI until a person decides. Nothing is marked allowed here.

Downgrade: refused while a decision is recorded (nothing a person said is dropped).

Revision ID: 0116_ai_use_permission
Revises: 0111_resellers
"""

from alembic import op
from sqlalchemy import text

revision = "0116_ai_use_permission"
down_revision = "0111_resellers"
branch_labels = None
depends_on = None

TABLES = ("research_sources", "research_items", "knowledge_sources", "knowledge_entries", "client_intelligence_items", "shared_knowledge_items")


def upgrade() -> None:
    for t in TABLES:
        op.execute(f"""
ALTER TABLE {t}
  ADD COLUMN ai_use text NOT NULL DEFAULT 'unknown' CHECK (ai_use IN ('unknown', 'allowed', 'refused')),
  ADD COLUMN ai_use_by text NULL CHECK (length(btrim(ai_use_by)) BETWEEN 1 AND 200),
  ADD COLUMN ai_use_at timestamptz NULL,
  ADD COLUMN ai_use_note text NULL CHECK (length(ai_use_note) <= 1000),
  ADD CONSTRAINT {t}_ai_use_has_a_person CHECK ((ai_use = 'unknown') = (ai_use_by IS NULL) AND (ai_use = 'unknown') = (ai_use_at IS NULL))""")


def downgrade() -> None:
    conn = op.get_bind()
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
        said = conn.execute(text(f"SELECT count(*) FROM {t} WHERE ai_use <> 'unknown'")).scalar()
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        if said:
            raise RuntimeError(f"{t}: {said} recorded decision(s) about AI use; nothing a person said is dropped")
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} DROP COLUMN ai_use, DROP COLUMN ai_use_by, DROP COLUMN ai_use_at, DROP COLUMN ai_use_note")
