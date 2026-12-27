"""Mission 45 (sandbox, pre-T00): who said whether AI may read a source (TR15-01). Additive.

``ai_use`` is ``unknown`` until a person says ``allowed`` or ``refused``; ``ai_use_by`` / ``ai_use_at`` / ``ai_use_note`` keep who said it, when
and what they relied on. It stands on every register a text can come from: the brand's research sources, the knowledge sources of the client and
the platform, the entries of the library, and on the texts that were written down without a source (``research_items`` and the two item tables).

A text of the two item tables carries the answer of the source or entry it came from (``ai_use_of_origin`` when it is written,
``ai_use_to_items`` when a person answers): a brand reads a client-wide text without seeing the row of its source.

Everything recorded before this migration stays ``unknown``: it is held back from AI until a person decides. Nothing is marked allowed here.

Downgrade: refused while a decision is recorded (nothing a person said is dropped).

Revision ID: 0116_ai_use_permission
Revises: 0104_adjacent_property
"""

from alembic import op
from sqlalchemy import text

revision = "0116_ai_use_permission"
down_revision = "0104_adjacent_property"
branch_labels = None
depends_on = None

TABLES = ("research_sources", "research_items", "knowledge_sources", "knowledge_entries", "client_intelligence_items", "shared_knowledge_items")
ITEMS, ORIGINS = TABLES[4:], TABLES[2:4]


def upgrade() -> None:
    for t in TABLES:
        op.execute(f"""
ALTER TABLE {t}
  ADD COLUMN ai_use text NOT NULL DEFAULT 'unknown' CHECK (ai_use IN ('unknown', 'allowed', 'refused')),
  ADD COLUMN ai_use_by text NULL CHECK (length(btrim(ai_use_by)) BETWEEN 1 AND 200),
  ADD COLUMN ai_use_at timestamptz NULL,
  ADD COLUMN ai_use_note text NULL CHECK (length(ai_use_note) <= 1000),
  ADD CONSTRAINT {t}_ai_use_has_a_person CHECK ((ai_use = 'unknown') = (ai_use_by IS NULL) AND (ai_use = 'unknown') = (ai_use_at IS NULL))""")
    # FOR SHARE: a text written while a person answers waits for that answer, so it never keeps an older one
    op.execute("""
CREATE FUNCTION ai_use_of_origin() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE o record;
BEGIN
  IF NEW.source_id IS NOT NULL THEN
    SELECT p.ai_use, p.ai_use_by, p.ai_use_at, p.ai_use_note INTO o FROM knowledge_sources p
     WHERE p.source_id = NEW.source_id AND p.tenant_id = NEW.tenant_id FOR SHARE;
  ELSIF NEW.entry_id IS NOT NULL THEN
    SELECT p.ai_use, p.ai_use_by, p.ai_use_at, p.ai_use_note INTO o FROM knowledge_entries p
     WHERE p.entry_id = NEW.entry_id AND p.tenant_id = NEW.tenant_id FOR SHARE;
  ELSE
    RETURN NEW;
  END IF;
  IF FOUND THEN
    NEW.ai_use := o.ai_use; NEW.ai_use_by := o.ai_use_by; NEW.ai_use_at := o.ai_use_at; NEW.ai_use_note := o.ai_use_note;
  ELSE  -- the writer cannot see where the text comes from: nobody's answer
    NEW.ai_use := 'unknown'; NEW.ai_use_by := NULL; NEW.ai_use_at := NULL; NEW.ai_use_note := NULL;
  END IF;
  RETURN NEW;
END $$""")
    op.execute("""
CREATE FUNCTION ai_use_to_items() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_TABLE_NAME = 'knowledge_sources' THEN
    UPDATE client_intelligence_items SET ai_use = NEW.ai_use, ai_use_by = NEW.ai_use_by, ai_use_at = NEW.ai_use_at, ai_use_note = NEW.ai_use_note
     WHERE source_id = NEW.source_id AND tenant_id = NEW.tenant_id;
    UPDATE shared_knowledge_items SET ai_use = NEW.ai_use, ai_use_by = NEW.ai_use_by, ai_use_at = NEW.ai_use_at, ai_use_note = NEW.ai_use_note
     WHERE source_id = NEW.source_id AND tenant_id = NEW.tenant_id;
  ELSE
    UPDATE client_intelligence_items SET ai_use = NEW.ai_use, ai_use_by = NEW.ai_use_by, ai_use_at = NEW.ai_use_at, ai_use_note = NEW.ai_use_note
     WHERE entry_id = NEW.entry_id AND source_id IS NULL AND tenant_id = NEW.tenant_id;
    UPDATE shared_knowledge_items SET ai_use = NEW.ai_use, ai_use_by = NEW.ai_use_by, ai_use_at = NEW.ai_use_at, ai_use_note = NEW.ai_use_note
     WHERE entry_id = NEW.entry_id AND source_id IS NULL AND tenant_id = NEW.tenant_id;
  END IF;
  RETURN NULL;
END $$""")
    for t in ITEMS:
        op.execute(f"CREATE TRIGGER {t}_ai_use_of_origin BEFORE INSERT ON {t} FOR EACH ROW EXECUTE FUNCTION ai_use_of_origin()")
    for t in ORIGINS:
        op.execute(f"CREATE TRIGGER {t}_ai_use_to_items AFTER UPDATE OF ai_use ON {t} FOR EACH ROW EXECUTE FUNCTION ai_use_to_items()")


def downgrade() -> None:
    conn = op.get_bind()
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
        said = conn.execute(text(f"SELECT count(*) FROM {t} WHERE ai_use <> 'unknown'")).scalar()
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        if said:
            raise RuntimeError(f"{t}: {said} recorded decision(s) about AI use; nothing a person said is dropped")
    for t in ITEMS:
        op.execute(f"DROP TRIGGER {t}_ai_use_of_origin ON {t}")
    for t in ORIGINS:
        op.execute(f"DROP TRIGGER {t}_ai_use_to_items ON {t}")
    op.execute("DROP FUNCTION ai_use_of_origin(), ai_use_to_items()")
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} DROP COLUMN ai_use, DROP COLUMN ai_use_by, DROP COLUMN ai_use_at, DROP COLUMN ai_use_note")
