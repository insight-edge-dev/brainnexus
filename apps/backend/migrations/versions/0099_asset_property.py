"""Mission 45 (TR01-01; sandbox, pre-T00): every stored file says for which page or channel it was made and for whom. Additive.

``media_asset_scopes``: one line per naming, the newest one counts. Nothing is changed or deleted: another naming is another line. Where the
line comes from is part of it: the ``work`` that made the file, the brand's ``only_property``, the files it was ``made_from``, or a
``person``. Only a person says that a file is for the whole brand (no property), and the system never names again what a person named.

Files that are there already get their line only where it is certain: exactly one property among the runs that made or packaged the file, or a
brand with one property. All others stay without a line and are shown as not named.

Downgrade: refused while a person has named a file; what the system wrote can be worked out again and goes with the table.

Revision ID: 0099_asset_property
Revises: 0098_visit_opt_outs
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0099_asset_property"
down_revision = "0098_visit_opt_outs"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"

DDL = """
CREATE TABLE media_asset_scopes (
  seq bigserial PRIMARY KEY,
  asset_id uuid NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NULL REFERENCES properties(property_id),
  audience text NULL CHECK (length(btrim(audience)) BETWEEN 1 AND 2000),
  basis text NOT NULL CHECK (basis IN ('work', 'only_property', 'made_from', 'person')),
  named_by text NOT NULL CHECK (length(named_by) BETWEEN 1 AND 200),
  named_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (property_id IS NOT NULL OR basis = 'person'),
  FOREIGN KEY (asset_id, tenant_id, brand_id) REFERENCES media_assets (asset_id, tenant_id, brand_id)
);
CREATE INDEX media_asset_scopes_newest ON media_asset_scopes (asset_id, seq DESC);
CREATE INDEX media_asset_scopes_property ON media_asset_scopes (tenant_id, brand_id, property_id);
CREATE FUNCTION media_asset_scope_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('media-asset-scope:' || NEW.asset_id::text));
  IF NEW.property_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM properties p WHERE p.property_id = NEW.property_id AND p.tenant_id = NEW.tenant_id
      AND p.brand_id = NEW.brand_id) THEN
    RAISE EXCEPTION 'a file belongs to a property of its own brand' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.basis <> 'person' AND EXISTS (SELECT 1 FROM media_asset_scopes s WHERE s.asset_id = NEW.asset_id) THEN
    RAISE EXCEPTION 'the file is named already, only a person names it again' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""
# after the files of before were filled in: the walls and the rules for every line that follows
WALLS = f"""
CREATE TRIGGER media_asset_scopes_rules BEFORE INSERT ON media_asset_scopes FOR EACH ROW EXECUTE FUNCTION media_asset_scope_rules();
CREATE TRIGGER media_asset_scopes_append_only BEFORE UPDATE OR DELETE ON media_asset_scopes FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER media_asset_scopes_no_truncate BEFORE TRUNCATE ON media_asset_scopes FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE media_asset_scopes ENABLE ROW LEVEL SECURITY;
ALTER TABLE media_asset_scopes FORCE ROW LEVEL SECURITY;
CREATE POLICY media_asset_scopes_brand ON media_asset_scopes USING ({BRAND}) WITH CHECK ({BRAND});
GRANT SELECT, INSERT ON media_asset_scopes TO {APP_ROLE};
GRANT USAGE ON SEQUENCE media_asset_scopes_seq_seq TO {APP_ROLE};
"""

LINE = ("INSERT INTO media_asset_scopes (asset_id, tenant_id, brand_id, property_id, audience, basis, named_by) SELECT a.asset_id, a.tenant_id,"
        " a.brand_id, p.property_id, nullif(left(btrim(p.identity->>'audience'), 2000), ''), {basis}, 'system:migration-0099' FROM media_assets a")
OF_RUNS = """
WITH runs AS (
  SELECT e.tenant_id, e.brand_id, e.execution_id, e.property_id, e.result FROM brain_executions e
    JOIN properties p ON p.property_id = e.property_id AND p.tenant_id = e.tenant_id AND p.brand_id = e.brand_id
), hit AS (
  SELECT r.tenant_id, r.brand_id, r.property_id, x.sha #>> '{}' AS sha FROM runs r CROSS JOIN LATERAL (
    SELECT jsonb_path_query(r.result, '$.stages[*].media[*].asset_sha256') AS sha
    UNION SELECT jsonb_path_query(r.result, '$.state.package.files[*].sha256')) x
  UNION SELECT r.tenant_id, r.brand_id, r.property_id, l.asset_sha256 FROM provider_request_links l
    JOIN runs r ON r.execution_id::text = l.execution_id AND r.tenant_id = l.tenant_id AND r.brand_id = l.brand_id
  UNION SELECT r.tenant_id, r.brand_id, r.property_id, a.sha256 FROM media_assets a
    CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(a.provenance->'derived_from') = 'array' THEN a.provenance->'derived_from'
                                                      ELSE '[]'::jsonb END) d(ref)
    JOIN runs r ON r.tenant_id = a.tenant_id AND r.brand_id = a.brand_id
                AND r.execution_id::text = substring(d.ref FROM 'production-run:([0-9a-f-]{36})')
), one AS (
  SELECT tenant_id, brand_id, sha, min(property_id) AS property_id FROM hit WHERE sha IS NOT NULL
   GROUP BY 1, 2, 3 HAVING count(DISTINCT property_id) = 1
)
""" + LINE.format(basis="'work'") + """
  JOIN one o ON o.tenant_id = a.tenant_id AND o.brand_id = a.brand_id AND o.sha = a.sha256
  JOIN properties p ON p.property_id = o.property_id
"""
OF_ONE = LINE.format(basis="'only_property'") + """
  JOIN properties p ON p.tenant_id = a.tenant_id AND p.brand_id = a.brand_id AND p.status <> 'archived'
 WHERE NOT EXISTS (SELECT 1 FROM media_asset_scopes s WHERE s.asset_id = a.asset_id)
   AND (SELECT count(*) FROM properties q WHERE q.tenant_id = a.tenant_id AND q.brand_id = a.brand_id AND q.status <> 'archived') = 1
"""
READ = ("brain_executions", "properties", "provider_request_links", "media_assets")


def _open(tables: tuple[str, ...], sql: tuple[str, ...]) -> None:
    """The walls bind the owner too: lifted for these statements, inside this one transaction, and set again."""
    for t in tables:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    for s in sql:
        op.execute(s)
    for t in tables:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    _open(READ, (OF_RUNS, OF_ONE))
    op.execute(WALLS)
    _open(("privacy_rules",), ("INSERT INTO privacy_rules (table_name, rule, what) VALUES ('media_asset_scopes', 'ERASE', 'for which page or channel a file was"
                               " made') ON CONFLICT (table_name) DO NOTHING",))
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    op.execute("ALTER TABLE media_asset_scopes NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM media_asset_scopes WHERE basis = 'person') THEN RAISE EXCEPTION 'NAMED_FILES_PRESENT: 0099 cannot be"
               " downgraded while a person has named a file (nothing is deleted)'; END IF; END $$")
    _open(("privacy_rules",), ("DELETE FROM privacy_rules WHERE table_name = 'media_asset_scopes'",))
    op.execute("DROP TABLE media_asset_scopes; DROP FUNCTION media_asset_scope_rules()")
