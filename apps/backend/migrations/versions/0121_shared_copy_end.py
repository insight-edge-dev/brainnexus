"""Mission 45 (sandbox, pre-T00): how the shared copy of a client's text ends for good (TR15-01, V4C24).

A client can share an anonymised copy of a text with every client. When it deletes the text, or is deleted itself, the copy ends for everybody and
its words leave. Three places refused that; each now lets exactly this one change pass:

* ``knowledge_promotions`` (the offer, a row of the client): when the text itself is deleted (its row says so), title and content become
  '(deleted)', and an offer nobody has decided yet ends as withdrawn. Who proposed, agreed and decided, when, and the hash stay.
* ``shared_knowledge_items`` (the copy, a row of the platform): it may lose the pointer to the offer only when it has ended and holds no words any
  more. What stays says that something existed, when and why it ended, and the hash of its words. Without the pointer the rows of the client can be
  erased.
* ``knowledge_references`` (what a piece used, append-only): the title of a shared text becomes '(deleted)' when the text was withdrawn from the
  brand. That a piece used it stays.

Downgrade: the rules of before; refused while a copy without its pointer exists (it cannot be given back).

Revision ID: 0121_shared_copy_end
Revises: 0116_ai_use_permission
"""

from alembic import op
from sqlalchemy import text

from brain_nexus.config.settings import load_settings

revision = "0121_shared_copy_end"
down_revision = "0116_ai_use_permission"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TAKE_OUT = """
  IF NEW.title = '(deleted)' AND NEW.content = '(deleted)'
     AND to_jsonb(NEW) - 'title' - 'content' - 'status' = to_jsonb(OLD) - 'title' - 'content' - 'status'
     AND NEW.status = (CASE WHEN OLD.status IN ('proposed', 'consented') THEN 'withdrawn' ELSE OLD.status END)
     AND EXISTS (SELECT 1 FROM client_intelligence_items i WHERE i.item_id = OLD.client_item_id AND i.tenant_id = OLD.tenant_id
                 AND i.status = 'revoked' AND i.content = '(deleted)') THEN
    RETURN NEW;
  END IF;"""
GUARD = """
CREATE OR REPLACE FUNCTION knowledge_promotions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN{take_out}
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.client_item_id <> OLD.client_item_id OR NEW.node_id <> OLD.node_id
     OR NEW.title <> OLD.title OR NEW.content <> OLD.content OR NEW.content_sha256 <> OLD.content_sha256
     OR NEW.stripped <> OLD.stripped OR NEW.proposed_by <> OLD.proposed_by OR NEW.proposed_at <> OLD.proposed_at
     OR NEW.proposed_by_user IS DISTINCT FROM OLD.proposed_by_user THEN
    RAISE EXCEPTION 'a promotion''s content and origin are immutable' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status <> OLD.status AND NOT (
       (OLD.status = 'proposed' AND NEW.status IN ('consented', 'rejected', 'withdrawn'))
    OR (OLD.status = 'consented' AND NEW.status IN ('approved', 'rejected', 'withdrawn'))) THEN
    RAISE EXCEPTION 'promotion transition % -> % is not allowed', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = OLD.status AND OLD.status IN ('approved', 'rejected', 'withdrawn') THEN
    RAISE EXCEPTION 'a % promotion is final', OLD.status USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$"""


KIND = """
ALTER TABLE shared_knowledge_items
  DROP CONSTRAINT shared_knowledge_items_kind_check,
  ADD CONSTRAINT shared_knowledge_items_kind_check CHECK (
      ((source_kind = 'curated_source') = (source_id IS NOT NULL))
      AND (((source_kind = 'promotion') = (promotion_id IS NOT NULL)){ended})
      AND ((source_kind = 'library') = (entry_id IS NOT NULL)) AND (node_id IS NOT NULL OR source_kind = 'library'))"""
ENDED = """
           OR (source_kind = 'promotion' AND status = 'revoked' AND title = '(deleted)' AND content = '(deleted)')"""
REFERENCES = """
CREATE FUNCTION knowledge_references_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND OLD.level = 'shared' AND NEW.title = '(deleted)' AND to_jsonb(NEW) - 'title' = to_jsonb(OLD) - 'title'
     AND EXISTS (SELECT 1 FROM revocation_tombstones t WHERE t.tenant_id = OLD.tenant_id AND t.brand_id = OLD.brand_id
                 AND t.subject_kind = 'knowledge_item' AND t.subject_id = OLD.item_id) THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'knowledge_references is append-only: only the title of a withdrawn shared text is taken out' USING ERRCODE = 'P0001';
END $$"""
TRIGGER = ("DROP TRIGGER knowledge_references_append_only ON knowledge_references",
           "CREATE TRIGGER knowledge_references_append_only BEFORE UPDATE OR DELETE ON knowledge_references FOR EACH ROW EXECUTE FUNCTION {f}()")


def upgrade() -> None:
    op.execute(GUARD.replace("{take_out}", TAKE_OUT))
    op.execute(KIND.replace("{ended}", ENDED))
    op.execute(REFERENCES)
    for sql in TRIGGER:
        op.execute(sql.replace("{f}", "knowledge_references_guard"))
    op.execute(f'GRANT UPDATE (title) ON knowledge_references TO "{APP_ROLE}"')


def downgrade() -> None:
    op.execute("ALTER TABLE shared_knowledge_items NO FORCE ROW LEVEL SECURITY")  # the owner must see every row
    cut = op.get_bind().execute(text("SELECT count(*) FROM shared_knowledge_items WHERE source_kind = 'promotion' AND promotion_id IS NULL")).scalar()
    op.execute("ALTER TABLE shared_knowledge_items FORCE ROW LEVEL SECURITY")
    if cut:
        raise RuntimeError(f"SHARED_COPIES_ENDED: {cut} shared copy(s) ended with the text of their client; the pointer cannot be given back")
    op.execute(f'REVOKE UPDATE (title) ON knowledge_references FROM "{APP_ROLE}"')
    for sql in TRIGGER:
        op.execute(sql.replace("{f}", "forbid_mutation"))
    op.execute("DROP FUNCTION knowledge_references_guard()")
    op.execute(KIND.replace("{ended}", ""))
    op.execute(GUARD.replace("{take_out}", ""))
