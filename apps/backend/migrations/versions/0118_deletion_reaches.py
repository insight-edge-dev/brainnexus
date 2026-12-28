"""Mission 45 (sandbox, pre-T00): the deletion of a client reaches every record it has to erase (V4C24). Additive.

``privacy_erase`` runs as the owner of the tables, and the tables bind their owner too (FORCE ROW LEVEL SECURITY). Where a table has one policy per
command and none for DELETE, the database erased nothing and said nothing. Now every table with the rule ERASE carries two policies:

* ``privacy_erase_sees`` (SELECT) and ``privacy_erase_takes`` (DELETE), for the owner role only: the application's role gets no right it did not have.
* open only while ``privacy_erase`` runs (it sets the switch and takes it back itself) and only for rows of the client the request is about.

``privacy_reach()`` puts them on every table that has the rule and lacks them. A later migration that adds such a table ends with
``SELECT privacy_reach()``; when one forgets it, the application refuses the deletion and names the table (``core/commercial/privacy.py``).

Downgrade: the policies go and the function is the one of 0065 again. No record is touched.

Revision ID: 0118_deletion_reaches
Revises: 0116_ai_use_permission
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0118_deletion_reaches"
down_revision = "0116_ai_use_permission"
branch_labels = None
depends_on = None

OWNER_ROLE = load_settings().db.owner_role
REACH = f"""
CREATE FUNCTION privacy_reach() RETURNS integer LANGUAGE plpgsql SET search_path = public, pg_temp AS $fn$
DECLARE t text; n integer := 0;
  mine constant text := 'tenant_id = current_setting(''app.tenant_id'', true) AND current_setting(''app.privacy_erase'', true) = ''on''';
BEGIN
  FOR t IN SELECT c.relname FROM pg_class c JOIN privacy_rules p ON p.table_name = c.relname AND p.rule = 'ERASE'
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p') AND c.relrowsecurity
              AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped)
              AND NOT EXISTS (SELECT 1 FROM pg_policy x WHERE x.polrelid = c.oid AND x.polname = 'privacy_erase_takes') LOOP
    EXECUTE format('CREATE POLICY privacy_erase_sees ON %I FOR SELECT TO "{OWNER_ROLE}" USING (%s)', t, mine);
    EXECUTE format('CREATE POLICY privacy_erase_takes ON %I FOR DELETE TO "{OWNER_ROLE}" USING (%s)', t, mine);
    n := n + 1;
  END LOOP;
  RETURN n;
END $fn$"""

# the function of 0065; {on} and {off} are the only difference
ERASE = """
CREATE OR REPLACE FUNCTION privacy_erase(p_request uuid, p_table text, p_count_only boolean) RETURNS jsonb
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE r privacy_requests%ROWTYPE; was text := coalesce(current_setting('app.brand_id', true), ''); by_brand boolean;
  b text; cond text; seen bigint := 0; gone bigint := 0; n bigint; one tid;
BEGIN
  SELECT * INTO r FROM privacy_requests WHERE request_id = p_request;
  IF NOT FOUND OR r.kind <> 'DELETION' OR r.tenant_id IS DISTINCT FROM current_setting('app.tenant_id', true) THEN
    RAISE EXCEPTION 'PRIVACY: there is no such request to delete';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM privacy_rules WHERE table_name = p_table AND rule = 'ERASE') THEN
    RAISE EXCEPTION 'PRIVACY: these records are not erased';
  END IF;
  IF NOT p_count_only AND (r.state <> 'approved' OR r.not_before > clock_timestamp()
      OR EXISTS (SELECT 1 FROM legal_holds h WHERE h.tenant_id = r.tenant_id AND h.kind = 'PLACED'
                 AND NOT EXISTS (SELECT 1 FROM legal_holds x WHERE x.lifts = h.entry_id))
      OR NOT EXISTS (SELECT 1 FROM tenants t WHERE t.tenant_id = r.tenant_id AND t.status = 'archived')) THEN
    RAISE EXCEPTION 'PRIVACY: not approved, still waiting, on legal hold, or the client is not archived';
  END IF;
  by_brand := EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass(p_table) AND attname = 'brand_id' AND NOT attisdropped);{on}
  IF NOT p_count_only THEN
    EXECUTE format('ALTER TABLE %I DISABLE TRIGGER USER', p_table);
  END IF;
  FOR b IN SELECT '' UNION SELECT brand_id FROM brands WHERE tenant_id = r.tenant_id ORDER BY 1 LOOP
    CONTINUE WHEN b <> '' AND NOT by_brand;
    PERFORM set_config('app.brand_id', b, true);
    cond := CASE WHEN NOT by_brand THEN 'tenant_id = $1 AND $2 = $2' WHEN b <> '' THEN 'tenant_id = $1 AND brand_id = $2'
            ELSE 'tenant_id = $1 AND $2 = $2 AND (brand_id IS NULL OR brand_id NOT IN (SELECT brand_id FROM brands WHERE tenant_id = $1))' END;
    EXECUTE format('SELECT count(*) FROM %I WHERE %s', p_table, cond) INTO n USING r.tenant_id, b;
    seen := seen + n;
    CONTINUE WHEN p_count_only OR n = 0;
    BEGIN
      EXECUTE format('DELETE FROM %I WHERE %s', p_table, cond) USING r.tenant_id, b;
      GET DIAGNOSTICS n = ROW_COUNT;
      gone := gone + n;
    EXCEPTION WHEN foreign_key_violation THEN  -- something that stays still needs a row: every other row goes
      FOR one IN EXECUTE format('SELECT ctid FROM %I WHERE %s', p_table, cond) USING r.tenant_id, b LOOP
        BEGIN
          EXECUTE format('DELETE FROM %I WHERE ctid = $1', p_table) USING one;
          {gone}
        EXCEPTION WHEN foreign_key_violation THEN NULL;
        END;
      END LOOP;
    END;
  END LOOP;
  IF NOT p_count_only THEN
    EXECUTE format('ALTER TABLE %I ENABLE TRIGGER USER', p_table);
  END IF;{off}
  PERFORM set_config('app.brand_id', was, true);
  RETURN jsonb_build_object('rows', seen, 'erased', gone, 'left', seen - gone);
END $$"""


def _erase(*, reach: bool) -> str:
    switch = "\n  PERFORM set_config('app.privacy_erase', '{}', true);"
    return (ERASE.replace("{on}", switch.format("on") if reach else "").replace("{off}", switch.format("") if reach else "")
            .replace("{gone}", "GET DIAGNOSTICS n = ROW_COUNT;\n          gone := gone + n;" if reach else "gone := gone + 1;"))


def upgrade() -> None:
    op.execute(REACH)
    op.execute("REVOKE ALL ON FUNCTION privacy_reach() FROM PUBLIC")
    op.execute(_erase(reach=True))
    op.execute("SELECT privacy_reach()")


def downgrade() -> None:
    op.execute(_erase(reach=False))
    op.execute("DO $$ DECLARE r record; BEGIN FOR r IN SELECT tablename, policyname FROM pg_policies WHERE schemaname = 'public' AND policyname IN"
               " ('privacy_erase_sees', 'privacy_erase_takes') LOOP EXECUTE format('DROP POLICY %I ON %I', r.policyname, r.tablename); END LOOP; END $$")
    op.execute("DROP FUNCTION privacy_reach()")
