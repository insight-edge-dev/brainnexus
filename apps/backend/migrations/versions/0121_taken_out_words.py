"""Mission 45 (sandbox, pre-T00): the words of a promotion leave with the client's text (TR15-01). Additive.

A client can delete a text for good. The anonymised copy it had offered to all clients stands in ``knowledge_promotions``, whose content is
immutable. ``knowledge_promotions_guard`` now lets exactly one change pass: when the text itself is deleted (its row says so), title and content
become '(deleted)', and an offer nobody has decided yet ends as withdrawn. Who proposed, agreed and decided, when, and the hash stay; nothing else
of the row may change with it, and the words of a text that is still there stay immutable. The same way 0079 takes a deleted text out of
``knowledge_chunks``.

Downgrade: the guard of 0043 again. No row is changed in either direction.

Revision ID: 0121_taken_out_words
Revises: 0116_ai_use_permission
"""

from alembic import op

revision = "0121_taken_out_words"
down_revision = "0116_ai_use_permission"
branch_labels = None
depends_on = None

TAKE_OUT = """
  IF NEW.title = '(deleted)' AND NEW.content = '(deleted)'
     AND to_jsonb(NEW) - 'title' - 'content' - 'status' = to_jsonb(OLD) - 'title' - 'content' - 'status'
     AND NEW.status = CASE WHEN OLD.status IN ('proposed', 'consented') THEN 'withdrawn' ELSE OLD.status END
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


def upgrade() -> None:
    op.execute(GUARD.replace("{take_out}", TAKE_OUT))


def downgrade() -> None:
    op.execute(GUARD.replace("{take_out}", ""))
