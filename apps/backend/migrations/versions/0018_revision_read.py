"""Read-only database revision fact for the application role (sandbox, pre-T00, batch 8 lane E). Additive.

W25 step 3 (A47 O47, recovery evidence) compares the code's migration head with the database revision. The
application role has no grant on ``alembic_version`` (least privilege), so the revision was reported "unknown".
This adds one ``SECURITY DEFINER`` function owned by the migration owner, with a fixed ``search_path`` (same pattern
as ``auth_session_lookup`` in 0013, ADR-0036 PROPOSED): ``bn_schema_revision()`` returns only the revision string(s)
(``version_num`` values, sorted, comma separated) and nothing else. No table, row or column grant is added: the app
role still cannot SELECT ``alembic_version`` and cannot write it. ``EXECUTE`` is revoked from PUBLIC and granted to
the application role only. The function takes no argument and reads no tenant data, so it needs no RLS predicate.

Revision ID: 0018_revision_read
Revises: 0017_identity_admin (relinearized at Batch 8 integration)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0018_revision_read"
down_revision = "0017_identity_admin"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role

DDL = r"""
CREATE FUNCTION bn_schema_revision() RETURNS text
  LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT string_agg(version_num, ',' ORDER BY version_num) FROM public.alembic_version
$$;
REVOKE ALL ON FUNCTION bn_schema_revision() FROM PUBLIC;
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute(f"GRANT EXECUTE ON FUNCTION bn_schema_revision() TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS bn_schema_revision()")
