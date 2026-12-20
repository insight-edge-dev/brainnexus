"""Identity administration: per-tenant account status (sandbox, pre-T00, batch 8 lane D). Additive.

* ``tenant_account_status``: one row per (tenant, user). ``status`` is ``active | suspended | disabled``. A
  suspended or disabled user cannot log in to that tenant and every session of theirs in it is refused (checked on
  each request by ``core.identity_store``). ``disabled`` is terminal (trigger): it can never go back to active or
  suspended. No row means ``active``. The row is tenant-owned (forced RLS tenant predicate), so a tenant admin can
  never suspend a user in another tenant, and ``users.disabled_at`` (global, cross-tenant) stays out of reach of a
  tenant admin. History of every change is in the HMAC-chained ``audit_log`` (written in the same transaction).
* Memberships, role changes and session revocation reuse the 0013 tables unchanged (roles stay immutable: a role
  change is revoke + new grant).
* No DELETE grant; UPDATE limited to the status columns.

Revision ID: 0017_identity_admin
Revises: 0016_media_assets (relinearized at Batch 8 integration)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0017_identity_admin"
down_revision = "0016_media_assets"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"

DDL = r"""
CREATE TABLE tenant_account_status (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  user_id uuid NOT NULL REFERENCES users(user_id),
  status text NOT NULL CHECK (status IN ('active','suspended','disabled')),
  reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 256),
  changed_by text NOT NULL CHECK (length(changed_by) BETWEEN 1 AND 128),
  changed_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, user_id)
);

CREATE FUNCTION tenant_account_status_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.user_id <> OLD.user_id THEN
    RAISE EXCEPTION 'tenant_account_status identity is immutable';
  END IF;
  IF OLD.status = 'disabled' THEN
    RAISE EXCEPTION 'a disabled account is terminal in this tenant';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER tenant_account_status_guard BEFORE UPDATE ON tenant_account_status
  FOR EACH ROW EXECUTE FUNCTION tenant_account_status_guard();
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute("ALTER TABLE tenant_account_status ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE tenant_account_status FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_account_status_tenant ON tenant_account_status USING ({TENANT_PRED})"
               f" WITH CHECK ({TENANT_PRED})")
    op.execute(f"GRANT SELECT, INSERT ON tenant_account_status TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (status, reason, changed_by, changed_at) ON tenant_account_status TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tenant_account_status")
    op.execute("DROP FUNCTION IF EXISTS tenant_account_status_guard()")
