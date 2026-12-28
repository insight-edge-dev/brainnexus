"""Mission 38: narrow the platform-administrator client listing (owner decision 2026-12-22, pending independent review).

0023 let a platform-admin transaction (``app.platform_admin=on``) SELECT every column of every ``tenants`` row through
the permissive policy ``tenants_platform_read`` (the app role, including ``settings``). This revision removes that
policy. Cross-client listing now happens only through three ``SECURITY DEFINER`` functions (owner role, pinned
``search_path``) that:

* refuse unless the calling transaction carries the platform-admin claim (set by ``core.clients.claim`` only after
  the deterministic ``require_platform_admin`` check: human, ``platform_admin`` role, operator tenant, MFA sessions);
* return only the administration fields (id, names, lifecycle status/reason, plan, version, timestamps), never
  ``settings`` or any tenant content, memory, credential, media, financial or analytics data;
* read through an owner-only policy ``tenants_platform_directory`` keyed on a function-internal setting, so the
  application role itself can never read another client's row (the same pattern as 0013 ``auth_session_lookup``).

Everything else stays under the tenant predicate. ``subscription_plans`` (no tenant data, no prices) is unchanged.
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0029_platform_directory"
down_revision = "0023_multi_client"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE = _DB.app_role
OWNER_ROLE = _DB.owner_role

GATE = """
  IF coalesce(current_setting('app.platform_admin', true), '') <> 'on' THEN
    RAISE EXCEPTION 'platform administrator claim required' USING ERRCODE = '42501';
  END IF;
  PERFORM set_config('app.platform_directory', 'on', true);"""

DDL = f"""
CREATE FUNCTION platform_client_directory(p_exclude text, p_q text, p_status text, p_limit integer, p_offset integer)
  RETURNS TABLE (tenant_id text, name text, display_name text, status text, status_reason text, plan_id text,
                 version integer, created_at timestamptz, updated_at timestamptz, total bigint)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN{GATE}
  RETURN QUERY SELECT t.tenant_id, t.name, t.display_name, t.status, t.status_reason, t.plan_id, t.version,
                      t.created_at, t.updated_at, count(*) OVER ()
    FROM public.tenants t
   WHERE t.tenant_id <> p_exclude
     AND (p_status IS NULL OR t.status = p_status)
     AND (p_q IS NULL OR strpos(lower(t.tenant_id), lower(p_q)) > 0
          OR strpos(lower(coalesce(t.display_name, t.name)), lower(p_q)) > 0)
   ORDER BY t.tenant_id
   LIMIT least(greatest(coalesce(p_limit, 50), 1), 200) OFFSET greatest(coalesce(p_offset, 0), 0);
  PERFORM set_config('app.platform_directory', '', true);
END $$;

CREATE FUNCTION platform_client_ids(p_exclude text) RETURNS SETOF text
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN{GATE}
  RETURN QUERY SELECT t.tenant_id FROM public.tenants t WHERE t.tenant_id <> p_exclude ORDER BY t.tenant_id;
  PERFORM set_config('app.platform_directory', '', true);
END $$;

CREATE FUNCTION platform_client_status_counts(p_exclude text) RETURNS TABLE (status text, n bigint)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN{GATE}
  RETURN QUERY SELECT t.status, count(*) FROM public.tenants t WHERE t.tenant_id <> p_exclude GROUP BY t.status;
  PERFORM set_config('app.platform_directory', '', true);
END $$;
"""

FUNCS = ("platform_client_directory(text, text, text, integer, integer)", "platform_client_ids(text)",
         "platform_client_status_counts(text)")


def upgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenants_platform_read ON tenants")
    op.execute(DDL)
    op.execute(f'CREATE POLICY tenants_platform_directory ON tenants FOR SELECT TO "{OWNER_ROLE}"'
               " USING (current_setting('app.platform_directory', true) = 'on')")
    for f in FUNCS:
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenants_platform_directory ON tenants")
    for f in FUNCS:
        op.execute(f"DROP FUNCTION IF EXISTS {f}")
    op.execute("CREATE POLICY tenants_platform_read ON tenants FOR SELECT"
               " USING (current_setting('app.platform_admin', true) = 'on')")
