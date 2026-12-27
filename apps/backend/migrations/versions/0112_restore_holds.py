"""Mission 45 lane COMMERCIAL (PROPOSED, sandbox, pre-T00; TR19-02, T081, TR11-04): after a restore nothing goes out twice. Additive.

* ``restore_marks``: this database says of itself that it was made here. The number of the transaction that wrote a mark stands in the row;
  a restored copy is written by another transaction, so the mark no longer fits there. ``restore_state()`` answers ``known`` or
  ``restored``; the timeline of the server counts as well (recovery to a point in time, change to a standby). No client data.
* ``restore_holds``: what was open when a backup was put back (a publication, an account, a paid run, the orders of a client). Written
  only by ``deploy_db.py post-restore``; the application can read it and never change it.
* ``restore_hold_decisions``: a named person compared one of them and released it, or said that it is done already. Append-only, once.
* ``publication_jobs_to_look_up`` leaves out what such a hold keeps, so the automatic lookup never decides it.

A backup from before this revision has no mark: put it back, migrate, run ``post-restore`` before anything else starts.

Downgrade: refused while a hold is recorded; it would let the restored work go on.

Revision ID: 0112_restore_holds
Revises: 0117_connector_records
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0112_restore_holds"
down_revision = "0117_connector_records"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
MARKS, HOLDS, DECISIONS = "restore_marks", "restore_holds", "restore_hold_decisions"
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
BRAND = "coalesce(current_setting('app.brand_id', true), '')"
OWN = f"{TENANT} AND ({BRAND} = '' OR brand_id IS NULL OR brand_id = {BRAND})"
# as apply_access_scope() writes it, but a hold on the whole client also counts for a person with chosen brands: it must stop their order
CHOSEN = ("coalesce(current_setting('app.access_scope', true), '') <> 'on' OR brand_id IS NULL"
          " OR brand_id = ANY(access_scope_list('app.access_brands'))")
SQL = f"""
CREATE TABLE {MARKS} (
  mark_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  kind text NOT NULL CHECK (kind IN ('made', 'restored')),
  written_in xid NOT NULL DEFAULT (pg_current_xact_id()::xid),
  timeline text NOT NULL DEFAULT left(pg_walfile_name(pg_current_wal_lsn()), 8),
  made_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE FUNCTION restore_state() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT CASE WHEN EXISTS (SELECT 1 FROM public.{MARKS} m WHERE m.xmin = m.written_in
    AND m.timeline = left(pg_walfile_name(pg_current_wal_lsn()), 8)) THEN 'known' ELSE 'restored' END
$$;
REVOKE ALL ON FUNCTION restore_state() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION restore_state() TO {APP_ROLE};
CREATE TABLE {HOLDS} (
  hold_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  mark_id uuid NOT NULL REFERENCES {MARKS}(mark_id),
  kind text NOT NULL CHECK (kind IN ('publication', 'account', 'paid_run', 'orders')),
  ref text NOT NULL CHECK (length(ref) BETWEEN 1 AND 200),
  held_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (hold_id, tenant_id),
  UNIQUE (mark_id, tenant_id, kind, ref),
  CHECK (brand_id IS NOT NULL OR kind = 'orders')
);
CREATE INDEX {HOLDS}_ref ON {HOLDS} (tenant_id, kind, ref);
CREATE TABLE {DECISIONS} (
  hold_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  decision text NOT NULL CHECK (decision IN ('release', 'done')),
  compared text NOT NULL CHECK (length(btrim(compared)) BETWEEN 3 AND 500),
  decided_by text NOT NULL CHECK (length(decided_by) BETWEEN 1 AND 200),
  human boolean NOT NULL CHECK (human),
  decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (hold_id, tenant_id) REFERENCES {HOLDS}(hold_id, tenant_id)
);
"""


def _look_up(held: str) -> str:
    """The function of 0051 with one more condition."""
    return f"""
CREATE OR REPLACE FUNCTION publication_jobs_to_look_up(p_stale_s integer, p_retry_s integer, p_tries integer, p_limit integer)
  RETURNS TABLE (tenant_id text, brand_id text, job_id uuid)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('app.publication_lookup', 'on', true);
  RETURN QUERY SELECT j.tenant_id, j.brand_id, j.job_id FROM public.publication_jobs j
   WHERE (j.state = 'DELIVERING' AND j.updated_at < now() - make_interval(secs => greatest(p_stale_s, 0)))
      OR (j.state = 'RECONCILE_REQUIRED' AND j.updated_at < now() - make_interval(secs => greatest(p_retry_s, 0)){held}
          AND (SELECT count(*) FROM public.publication_job_events e
                WHERE e.job_id = j.job_id AND e.event = 'reconcile_unresolved') < p_tries)
   ORDER BY j.updated_at LIMIT least(greatest(coalesce(p_limit, 50), 1), 500);
  PERFORM set_config('app.publication_lookup', '', true);
END $$"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again in the same transaction (as in 0081)."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(SQL)
    for t in (MARKS, HOLDS, DECISIONS):
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    for t in (HOLDS, DECISIONS):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_own ON {t} USING ({OWN}) WITH CHECK ({OWN})")
        op.execute(f"CREATE POLICY access_scope ON {t} AS RESTRICTIVE FOR SELECT USING ({CHOSEN})")
    op.execute(f"GRANT SELECT ON {HOLDS} TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON {DECISIONS} TO {APP_ROLE}")
    op.execute(_look_up(" AND j.last_code IS DISTINCT FROM 'RESTORED'"))
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{HOLDS}', 'ERASE', 'what was compared after a restore'),"
           f" ('{DECISIONS}', 'ERASE', 'what was compared after a restore') ON CONFLICT DO NOTHING")
    op.execute(f"INSERT INTO {MARKS} (kind) VALUES ('made')")
    op.execute("DO $$ BEGIN IF restore_state() <> 'known' THEN RAISE EXCEPTION 'RESTORE_MARK: the mark of this database does not fit'; END IF; END $$")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {HOLDS} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute(f"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM {HOLDS}) THEN
    RAISE EXCEPTION 'RESTORE_HOLDS_PRESENT: 0112 cannot be downgraded while work is or was held after a restore';
  END IF;
END $$""")
    _rules(f"DELETE FROM privacy_rules WHERE table_name IN ('{HOLDS}', '{DECISIONS}')")
    op.execute(_look_up(""))
    op.execute(f"DROP TABLE {DECISIONS}")
    op.execute(f"DROP TABLE {HOLDS}")
    op.execute("DROP FUNCTION restore_state()")
    op.execute(f"DROP TABLE {MARKS}")
